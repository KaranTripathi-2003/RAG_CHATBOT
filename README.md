# Ask My Notes

Ask questions about your own documents and get answers with sources you can check. Upload files or
add web pages, and an AI agent plans the search, judges what it found, tries again if that is not
enough, and checks its answer before you rely on it.

## How the agent works

Basic RAG searches once and answers from whatever comes back. Here a
[LangGraph](https://langchain-ai.github.io/langgraph/) workflow makes decisions along the way:

```mermaid
flowchart TD
    Q([Question]) --> P[Plan]
    P -->|needs documents| R[Search documents]
    P -->|asks for a summary| S[Read whole documents]
    P -->|needs current information| W[Search the web]
    P -->|small talk| C[Reply]
    R --> G{Relevant and enough?}
    G -->|yes| A[Write the answer with citations]
    G -->|no| RW[Try different words] --> R
    G -->|out of retries, web allowed| W
    G -->|out of retries, web not allowed| A
    S --> A
    W --> A
    A --> V{Supported by the sources?}
    V -->|no, first time| A
    V -->|yes| D([Done])
    V -->|still no| F([Done, with a warning])
```

| Step | What it does |
| --- | --- |
| **Plan** | Picks a route, rewrites follow-ups such as "and the second one?" so they stand alone, and splits complex questions into up to three searches |
| **Search** | Combines meaning-based (vector) and exact-word (BM25) search with reciprocal rank fusion, and keeps one long document from hiding shorter ones |
| **Grade** | Finds the passages that answer each part of the question, drops the rest, and notes which parts are still missing |
| **Rewrite** | Searches again for the missing parts with different words, up to `MAX_REWRITES` times, and stops early once nothing new turns up |
| **Verify** | Looks for claims the sources do not state, rewrites the answer once without them, and shows a warning if it still fails |

The interface shows each step as it happens, streams the answer, and links every citation to the
passage it came from.

**Guide:** the compass opens an interactive guide, with first steps that tick themselves off, example
questions, and an animation of how the agent works. New users are pointed to it. If you change the
workflow in `backend/agent/graph.py`, update the examples in `frontend/src/Guide.tsx` to match.

**Voice:** click the microphone to speak a question, or **Listen** to hear an answer. This uses the
browser's Web Speech API. Chrome and Edge support both; where a browser lacks one, its button is
hidden. The microphone only works on `localhost` or over HTTPS.

## Run it

You need Python 3.11 or newer (developed on 3.14), Node.js 22 or newer, and a free
[Groq API key](https://console.groq.com/keys).

**1. Install**

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS and Linux: source .venv/bin/activate
pip install -r requirements.txt

cd frontend
npm install
npm run build
cd ..
```

**2. Add your key.** Copy `.env.example` to `.env` and set `GROQ_API_KEY`.

**3. Start**

```bash
uvicorn api:app --app-dir backend
```

Open <http://localhost:8000>. The first upload downloads the embedding model (about 90 MB), so it
takes longer than later ones.

### Develop

Run the API with `uvicorn api:app --app-dir backend --reload`, and in a second terminal run
`npm run dev` in `frontend`. Open <http://localhost:5173>; changes appear as you save. API docs are
at <http://localhost:8000/docs>.

### Test

```bash
pip install -r requirements-dev.txt
pytest -n 4
ruff check backend
cd frontend && npm test
```

Tests replace the language model with scripted replies, so they need no API key. They check the
workflow, not how good the answers are.

To measure how often search finds the right passage, run `python backend/evals/retrieval.py`. It
downloads a few Wikipedia articles and asks 30 questions with known answers, without an API key. Use
it to compare results before and after changing anything in `backend/rag`.

## Project layout

```
backend/
  agent/graph.py      the workflow: steps, routing, citations
  agent/prompts.py    every prompt
  agent/llm.py        model setup and JSON decisions
  rag/loader.py       reads PDF, DOCX, TXT, MD, CSV and web pages
  rag/store.py        vector store, separated by user
  rag/retriever.py    hybrid search
  api.py              HTTP API and streaming
  auth.py, database.py, config.py
frontend/src/         React and TypeScript app
```

All settings are listed in [`.env.example`](.env.example) and [`backend/config.py`](backend/config.py).

## Privacy and security

- Each user can only search, list and delete their own documents and chats.
- Passages relevant to a question, and the recent conversation, are sent to Groq to write the
  answer. Embeddings are computed on your machine.
- Web search is off until you tick **Allow web search**. While it is on, questions may be sent to a
  public search engine.
- Voice input may send your speech to your browser maker's speech service, such as Google's for
  Chrome. The app itself never receives the audio, only the text.
- Uploaded files are deleted after their text is indexed. The text stays in `data/`.
- Web pages on private or local network addresses are refused.

## Limits

- Scanned PDFs have no text to read. Run OCR on them first.
- Summaries of long documents use an even sample of sections, and the answer says so.
- A typical question takes four model calls, two to each model. Groq accounts limited to 100 requests
  a day per model can therefore answer about 50 questions a day.
- Storage is local (SQLite and Chroma), which suits one server process.
- There is no limit on login attempts. Add one, and HTTPS, before putting this on the internet.

## Upgrading from the first version

Existing accounts, chats and indexed documents keep working. You will need to log in again unless
you had set `SECRET_KEY`. Documents indexed before the upgrade are still searched, but they do not
appear in the document list, so upload them again if you want to select or delete them.
