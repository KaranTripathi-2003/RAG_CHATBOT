"""Turn files and web pages into LangChain documents."""
import csv
import ipaddress
import os
import socket
from urllib.parse import urljoin, urlparse

import docx
import requests
from bs4 import BeautifulSoup, NavigableString
from langchain_core.documents import Document
from pypdf import PdfReader

MAX_PAGE_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5


def _read_text(path: str) -> str:
    with open(path, "rb") as f:
        data = f.read()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    return text.replace("\r\n", "\n")


def _load_pdf(path: str) -> list[Document]:
    return [
        Document(page_content=page.extract_text() or "", metadata={"page": number})
        for number, page in enumerate(PdfReader(path).pages, start=1)
    ]


def _load_docx(path: str) -> list[Document]:
    file = docx.Document(path)
    parts = []
    for block in file.iter_inner_content():
        if hasattr(block, "rows"):
            parts += [" | ".join(cell.text for cell in row.cells) for row in block.rows]
        else:
            parts.append(block.text)
    return [Document(page_content="\n".join(parts))]


def _load_csv(path: str) -> list[Document]:
    rows = csv.DictReader(_read_text(path).splitlines(keepends=True), restval="", restkey="extra")
    return [Document(page_content="\n".join(f"{k}: {v}" for k, v in row.items())) for row in rows]


def _load_txt(path: str) -> list[Document]:
    return [Document(page_content=_read_text(path))]


LOADERS = {
    ".pdf": _load_pdf,
    ".docx": _load_docx,
    ".csv": _load_csv,
    ".txt": _load_txt,
    ".md": _load_txt,
}


def load_document(file_path: str, name: str) -> list[Document]:
    """Load a file, labelling every page with the name the user knows it by."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in LOADERS:
        raise ValueError(f"Unsupported format '{ext}'. Supported: {', '.join(LOADERS)}")
    docs = [d for d in LOADERS[ext](file_path) if d.page_content.strip()]
    if not docs:
        raise ValueError("No readable text found. Scanned PDFs need OCR first.")
    for doc in docs:
        doc.metadata["source"] = name
    return docs


def check_public_url(url: str) -> None:
    """Reject URLs that would let a user reach this server's private network."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Enter a full http:// or https:// address.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise ValueError(f"Could not find the site '{parsed.hostname}'.")
    if any(not ipaddress.ip_address(info[4][0]).is_global for info in infos):
        raise ValueError("Private and local addresses are not allowed.")


def _page_text(soup: BeautifulSoup) -> str:
    return "\n".join(line for line in soup.get_text("\n", strip=True).splitlines() if line)


def _extract_text(html: bytes) -> tuple[str, str]:
    """Return a page's title and its readable text, without menus and link lists."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "svg"]):
        tag.decompose()
    everything = _page_text(soup)

    # Many sites build menus from plain lists, so drop lists that are nearly all links.
    for block in soup(["ul", "ol"]):
        if block.decomposed:
            continue
        links = block.find_all("a")
        linked = sum(len(a.get_text(strip=True)) for a in links)
        if len(links) >= 3 and linked > 0.8 * len(block.get_text(strip=True)):
            block.decompose()
    # Use the marked main content, unless it holds too little to be the real text.
    areas = [soup, *soup.find_all(["main", "article"]), *soup.select("[role=main]")]
    texts = [_page_text(area) for area in areas]
    longest = max(texts[1:], key=len, default="")
    content = texts[0]
    if len(longest) > 0.3 * len(content):
        content = longest
    elif len(headings := soup("h1")) == 1:
        # Otherwise start at the page's one main heading, since menus usually come before it.
        following = headings[0].find_all_next(string=lambda s: type(s) is NavigableString)
        article = "\n".join(line.strip() for line in following if line.strip())
        if len(article) > 0.5 * len(content):
            content = article
    # A page that is only links, such as an index, is still worth reading.
    return title, content if len(content) >= 200 else everything


def load_from_url(url: str) -> list[Document]:
    """Fetch a web page and keep its readable text."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        check_public_url(current)  # every hop, since a public page can redirect to a private one
        with requests.get(
            current,
            timeout=15,
            stream=True,
            allow_redirects=False,
            headers={"User-Agent": "Mozilla/5.0 (compatible; AskMyNotes/3.0)"},
        ) as response:
            if response.is_redirect:
                current = urljoin(current, response.headers["Location"])
                continue
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if not content_type.startswith("text/") and "html" not in content_type:
                raise ValueError(f"Expected a web page but got '{content_type or 'unknown'}'.")
            body = b""
            for part in response.iter_content(65536):
                body += part
                if len(body) > MAX_PAGE_BYTES:
                    raise ValueError("That page is too large to index.")
            break
    else:
        raise ValueError("Too many redirects.")

    title, content = _extract_text(body)
    if not content:
        raise ValueError("No readable text found on that page.")
    return [Document(page_content=content, metadata={"source": title or url, "url": url})]
