import sqlite3
import uuid

import docx
import pytest
from langchain_core.documents import Document

from rag import loader, tables
from rag.chunker import split_documents
from rag.loader import check_public_url, load_document, load_from_url
from rag.retriever import fuse, hybrid_search
from rag.store import delete_chunks, get_chunks, source_name, store_chunks


def add(user_id, *texts):
    doc_id = uuid.uuid4().hex
    chunks = [
        Document(page_content=t, metadata={"source": "a.txt", "chunk_index": i})
        for i, t in enumerate(texts)
    ]
    store_chunks(chunks, doc_id, user_id)
    return doc_id


def test_rrf_prefers_chunks_found_by_both_searches():
    a, b, c = (Document(id=i, page_content=i) for i in "abc")
    assert next(d.id for d in fuse([[a, b], [c, b]])) == "b"


def test_exact_terms_are_found_and_users_are_isolated():
    alice, bob = uuid.uuid4().hex, uuid.uuid4().hex
    add(alice, *[f"filler sentence number {i}" for i in range(30)], "error code XK-4471 means overheat")
    add(bob, "bob's secret about XK-4471")
    found = hybrid_search(["XK-4471"], alice, k=3)
    assert "overheat" in found[0].page_content
    assert not any("bob" in d.page_content for d in found)
    assert hybrid_search(["XK-4471"], "nobody") == []


def test_a_long_document_does_not_hide_a_short_one():
    user = uuid.uuid4().hex
    add(user, *[f"ATP energy ATP energy plant leaf {i}" for i in range(60)])
    short = add(user, "Animal mitochondria and many other unrelated lecture topics also cover ATP")
    found = hybrid_search(["ATP energy"], user, k=5)
    assert len(found) == 6
    assert found[-1].metadata["doc_id"] == short


def test_chunks_keep_reading_order_and_delete_is_scoped_to_the_owner():
    user = uuid.uuid4().hex
    doc_id = add(user, *[f"part {i}" for i in range(12)])
    assert [d.page_content for d in get_chunks(user)] == [f"part {i}" for i in range(12)]
    delete_chunks(doc_id, "attacker")
    assert len(get_chunks(user)) == 12
    delete_chunks(doc_id, user)
    assert get_chunks(user) == []


def test_loaders(tmp_path):
    (tmp_path / "a.txt").write_bytes("caf\xe9".encode("cp1252"))
    assert load_document(str(tmp_path / "a.txt"), "n.txt")[0].page_content == "café"

    (tmp_path / "a.csv").write_text('name,note\nAda,"two\nlines"\nBob\n', encoding="utf-8")
    rows = load_document(str(tmp_path / "a.csv"), "n.csv")
    assert rows[0].page_content == "name: Ada\nnote: two\nlines"
    assert rows[1].page_content == "name: Bob\nnote: "
    assert rows[0].metadata["source"] == "n.csv"

    file = docx.Document()
    file.add_paragraph("Intro")
    table = file.add_table(1, 2)
    table.cell(0, 0).text, table.cell(0, 1).text = "k", "v"
    file.save(tmp_path / "a.docx")
    assert load_document(str(tmp_path / "a.docx"), "n.docx")[0].page_content == "Intro\nk | v"

    (tmp_path / "empty.txt").write_text("  ")
    with pytest.raises(ValueError, match="No readable text"):
        load_document(str(tmp_path / "empty.txt"), "empty.txt")


def make_pdf(*pages):
    """The smallest PDF with one line of text per page."""
    kids = " ".join(f"{i * 2 + 4} 0 R" for i in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {i * 2 + 5} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    body, offsets = "%PDF-1.4\n", []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    return (
        f"{body}xref\n0 {size}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF"
    ).encode()


def test_pdf_pages_are_numbered_and_blank_ones_skipped(tmp_path):
    (tmp_path / "a.pdf").write_bytes(make_pdf("First page", "", "Third page"))
    docs = load_document(str(tmp_path / "a.pdf"), "a.pdf")
    assert [(d.page_content.strip(), d.metadata["page"]) for d in docs] == [
        ("First page", 1), ("Third page", 3),
    ]


def test_documents_from_the_first_version_show_their_real_name():
    old = {"source": f"C:/data/uploads/{'a' * 32}_bio.pdf", "filename": f"{'a' * 32}_bio.pdf"}
    assert source_name(Document(page_content="", metadata=old)) == "bio.pdf"


def test_chunks_are_numbered():
    chunks = split_documents([Document(page_content="word " * 1000)])
    assert [c.metadata["chunk_index"] for c in chunks] == list(range(len(chunks)))


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8000/", "http://localhost/", "http://169.254.169.254/latest/meta-data",
    "http://10.0.0.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "file:///etc/passwd", "nonsense",
])
def test_private_addresses_are_rejected(url):
    with pytest.raises(ValueError):
        check_public_url(url)


def test_redirect_to_a_private_address_is_rejected(monkeypatch):
    class Redirect:
        is_redirect, headers = True, {"Location": "http://127.0.0.1/admin"}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    monkeypatch.setattr(loader.requests, "get", lambda *a, **k: Redirect())
    with pytest.raises(ValueError, match="Private"):
        load_from_url("http://8.8.8.8/")


def test_web_pages_lose_their_menus_but_keep_the_article():
    menu = "<ul>" + "".join(f"<li><a href='/{i}'>Course {i}</a></li>" for i in range(9)) + "</ul>"
    article = "<p>Fine-tuning adapts a model. " + "It needs less data. " * 20 + "</p>"
    points = "<ul><li>Cheaper, as <a href='/x'>shown here</a> in detail</li><li>Faster</li></ul>"
    page = f"<title>T</title><body><div>{menu}</div><div>Sign in</div><article>{article}{points}</article>"
    title, text = loader._extract_text(page.encode())
    assert title == "T"
    assert "Course" not in text and "Sign in" not in text
    assert "adapts a model" in text and "shown here" in text and "Faster" in text


def test_a_page_of_only_links_is_still_read():
    _, text = loader._extract_text(b"<ul><li><a>One</a></li><li><a>Two</a></li><li><a>Three</a></li></ul>")
    assert text == "One\nTwo\nThree"


def test_text_before_the_only_main_heading_is_dropped_if_most_of_the_page_follows_it():
    body = "<h1>Tides</h1><!-- ad --><p>" + "The moon pulls the sea. " * 20 + "</p>"
    _, text = loader._extract_text(f"<div>Jobs</div><div>Sale</div>{body}".encode())
    assert text.startswith("Tides\nThe moon") and "ad" not in text.split()

    _, text = loader._extract_text(f"<p>{'Important opening. ' * 20}</p><h1>Notes</h1><p>Short.</p>".encode())
    assert "Important opening." in text and "Short." in text


SALES = """Region,Amount,Code,Note
North,"$1,200.50",007,
South,300,008,late
north,99.5,009,
"""


def test_csv_columns_get_their_types():
    columns, rows = tables.read_csv(SALES)
    assert columns == ["Region", "Amount", "Code", "Note"]
    assert rows[0] == ["North", 1200.5, "007", None]
    assert tables.read_csv('a,A,"b""c",\n1,2,3,4')[0] == ["a", "A 2", "bc", "column 4"]
    assert tables.read_csv("only one column\nx") is None


@pytest.mark.parametrize("text, number", [
    ("45%", 45), ("-3.5", -3.5), ("1,20,000", 120000), ("1,5", None), ("2024-01-02", None),
    ("", None), ("$", None), ("₹ 500", 500),
])
def test_numbers_are_recognized(text, number):
    assert tables._number(text) == number


def test_sql_reads_every_row_and_nothing_else():
    table = tables.Table("sales.csv", *tables.read_csv(SALES))
    sql = 'SELECT LOWER("Region") AS r, SUM("Amount") AS total FROM t1 GROUP BY r ORDER BY total DESC'
    assert tables.run_sql([table], sql) == (["r", "total"], [("north", 1300.0), ("south", 300.0)], False)
    for bad in (
        "DROP TABLE t1", "DELETE FROM t1", "ATTACH 'x.db' AS x", "PRAGMA table_info(t1)", "",
        "SELECT 1; SELECT 2", "SELECT zeroblob(900000000)",
    ):
        with pytest.raises((sqlite3.Error, sqlite3.Warning)):
            tables.run_sql([table], bad)


def test_endless_sql_is_stopped(monkeypatch):
    monkeypatch.setattr(tables, "MAX_SECONDS", 0.2)
    table = tables.Table("n.csv", ["n", "m"], [[i, i] for i in range(2000)])
    with pytest.raises(sqlite3.OperationalError):
        tables.run_sql([table], "SELECT COUNT(*) FROM t1 a, t1 b, t1 c, t1 d")
