import { ChevronDown, FileSpreadsheet, FileText, Globe, LoaderCircle, Plus, UploadCloud } from "lucide-react";
import { useState, type DragEvent, type SubmitEvent } from "react";
import { api, type Doc } from "./api";
import { DeleteButton } from "./DeleteButton";

type Props = {
  maxMb: number | undefined; // the largest file the server accepts, once known
  docs: Doc[];
  scope: Set<string>;
  setScope: (scope: Set<string>) => void;
  refresh: () => Promise<void>;
  onAsk: (question: string, doc: string) => void;
  onError: (e: unknown) => void;
};

const MB = 1024 * 1024;

function DocIcon({ doc }: { doc: Doc }) {
  if (doc.kind === "url") return <Globe size={18} aria-hidden />;
  if (doc.name.toLowerCase().endsWith(".csv")) return <FileSpreadsheet size={18} aria-hidden />;
  return <FileText size={18} aria-hidden />;
}

export function Library({ maxMb, docs, scope, setScope, refresh, onAsk, onError }: Props) {
  const [busy, setBusy] = useState("");
  const [problems, setProblems] = useState<string[]>([]);
  const [url, setUrl] = useState("");
  const [dragging, setDragging] = useState(false);
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [writing, setWriting] = useState<Set<string>>(new Set());
  const [failures, setFailures] = useState<Record<string, string>>({});

  /** Open a document's overview, writing it first if it has none. */
  async function introduce(id: string) {
    setOpenDoc(id);
    setFailures(({ [id]: _, ...rest }) => rest);
    setWriting((old) => new Set(old).add(id));
    try {
      await api.overview(id);
      await refresh();
    } catch (e) {
      setFailures((old) => ({ ...old, [id]: (e as Error).message }));
    }
    setWriting((old) => new Set([...old].filter((other) => other !== id)));
  }

  function toggleOverview(doc: Doc) {
    if (openDoc === doc.doc_id) setOpenDoc(null);
    else if (doc.summary || writing.has(doc.doc_id)) setOpenDoc(doc.doc_id);
    else introduce(doc.doc_id);
  }

  async function upload(chosen: File[]) {
    // Say so at once, instead of after sending the whole file.
    const tooBig = (f: File) => maxMb !== undefined && f.size > maxMb * MB;
    const files = chosen.filter((f) => !tooBig(f));
    const failed = chosen.filter(tooBig).map(
      (f) => `${f.name} is ${Math.ceil((f.size / MB) * 10) / 10} MB. Files can be up to ${maxMb} MB each.`,
    );
    setProblems([]);
    for (const [i, file] of files.entries()) {
      setBusy(`Indexing ${file.name}${files.length > 1 ? ` (${i + 1} of ${files.length})` : ""}`);
      try {
        const { doc_id } = await api.upload(file);
        await refresh();
        introduce(doc_id); // carries on while the next file uploads
      } catch (e) {
        failed.push(`${file.name}: ${(e as Error).message}`);
      }
    }
    setProblems(failed);
    setBusy("");
  }

  async function addUrl(event: SubmitEvent) {
    event.preventDefault();
    setBusy("Reading the page");
    setProblems([]);
    try {
      const { doc_id } = await api.addUrl(url);
      setUrl("");
      await refresh();
      introduce(doc_id);
    } catch (e) {
      setProblems([(e as Error).message]);
    }
    setBusy("");
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    if (!busy && event.dataTransfer.files.length) upload([...event.dataTransfer.files]);
  }

  function toggle(id: string) {
    const next = new Set(scope);
    if (!next.delete(id)) next.add(id);
    setScope(next);
  }

  async function remove(id: string) {
    try {
      await api.deleteDocument(id);
      await refresh();
    } catch (e) {
      onError(e);
    }
  }

  return (
    <div className="library">
      <label
        className={`dropzone${dragging ? " dragging" : ""}${busy ? " busy" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
      >
        {busy ? <LoaderCircle size={22} className="spin" aria-hidden /> : <UploadCloud size={22} aria-hidden />}
        {busy ? (
          <span role="status">{busy}</span>
        ) : (
          <span><strong>Choose files</strong> or drop them here<small>PDF, Word, text, Markdown or CSV{maxMb !== undefined && `, up to ${maxMb} MB each`}</small></span>
        )}
        <input
          type="file"
          multiple
          aria-label="Choose files to upload"
          accept=".pdf,.docx,.txt,.md,.csv"
          disabled={Boolean(busy)}
          onChange={(e) => {
            const files = [...(e.target.files ?? [])];
            e.target.value = ""; // so the same file can be chosen again
            upload(files);
          }}
        />
      </label>
      <form className="url-form" onSubmit={addUrl}>
        <input
          type="url"
          required
          aria-label="Web page address"
          placeholder="Or paste a web page link"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
        <button className="icon" aria-label="Add web page" title="Add web page" disabled={Boolean(busy)}>
          <Plus size={18} />
        </button>
      </form>
      {problems.map((p) => <p key={p} className="alert" role="alert">{p}</p>)}

      {docs.length > 0 && (
        <>
          <div className="scope-line">
            <span>{scope.size ? `Searching ${scope.size} of ${docs.length}` : "Searching all documents"}</span>
            {scope.size > 0 && <button className="link" onClick={() => setScope(new Set())}>Search all</button>}
          </div>
          <ul className="docs">
            {docs.map((d) => (
              <li key={d.doc_id} className={scope.has(d.doc_id) ? "doc selected" : "doc"}>
                <div className="doc-row">
                  <label title={d.name}>
                    <input
                      type="checkbox"
                      aria-label={`Search only ${d.name}`}
                      checked={scope.has(d.doc_id)}
                      onChange={() => toggle(d.doc_id)}
                    />
                    <DocIcon doc={d} />
                    <span>
                      {d.name}
                      <small>{d.chunks === 1 ? "1 section" : `${d.chunks} sections`}</small>
                    </span>
                  </label>
                  <DeleteButton label={d.name} onDelete={() => remove(d.doc_id)} />
                  <button
                    className="icon expand"
                    aria-expanded={openDoc === d.doc_id}
                    aria-label={`Overview of ${d.name}`}
                    title="Overview"
                    onClick={() => toggleOverview(d)}
                  >
                    <ChevronDown size={17} />
                  </button>
                </div>
                {openDoc === d.doc_id && (
                  <div className="overview">
                    {d.summary && <p>{d.summary}</p>}
                    {writing.has(d.doc_id) && !d.summary && (
                      <p role="status"><LoaderCircle size={15} className="spin" aria-hidden /> Reading it for you</p>
                    )}
                    {failures[d.doc_id] && (
                      <p>
                        {failures[d.doc_id]}{" "}
                        <button className="link" onClick={() => introduce(d.doc_id)}>Try again</button>
                      </p>
                    )}
                    {d.questions.map((q) => (
                      <button key={q} className="ask" onClick={() => onAsk(q, d.doc_id)}>{q}</button>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
