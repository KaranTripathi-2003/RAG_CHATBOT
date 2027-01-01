import { Link, Upload } from "lucide-react";
import { useState, type SubmitEvent } from "react";
import { api, type Doc } from "./api";
import { DeleteButton } from "./DeleteButton";

type Props = {
  docs: Doc[];
  scope: Set<string>;
  setScope: (scope: Set<string>) => void;
  refresh: () => Promise<void>;
  onError: (e: unknown) => void;
};

export function Library({ docs, scope, setScope, refresh, onError }: Props) {
  const [busy, setBusy] = useState("");
  const [problems, setProblems] = useState<string[]>([]);
  const [url, setUrl] = useState("");

  async function upload(files: File[]) {
    const failed: string[] = [];
    for (const file of files) {
      setBusy(`Indexing ${file.name}…`);
      try {
        await api.upload(file);
      } catch (e) {
        failed.push(`${file.name}: ${(e as Error).message}`);
      }
    }
    setProblems(failed);
    setBusy("");
    await refresh();
  }

  async function addUrl(event: SubmitEvent) {
    event.preventDefault();
    setBusy("Reading the page…");
    setProblems([]);
    try {
      await api.addUrl(url);
      setUrl("");
    } catch (e) {
      setProblems([(e as Error).message]);
    }
    setBusy("");
    await refresh();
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
    <section className="library" aria-label="Documents">
      <h2>Documents</h2>
      <p className="muted small">
        {scope.size ? `Searching ${scope.size} of ${docs.length}` : "Searching all. Tick some to narrow it."}
      </p>
      <div className="doc-list">
        {docs.map((d) => (
          <div key={d.doc_id} className="row">
            <label className="row-main" title={d.name}>
              <input type="checkbox" checked={scope.has(d.doc_id)} onChange={() => toggle(d.doc_id)} />
              <span>{d.name}</span>
            </label>
            <DeleteButton label={d.name} onDelete={() => remove(d.doc_id)} />
          </div>
        ))}
      </div>
      <label className={busy ? "upload disabled" : "upload"}>
        <Upload size={15} /> Upload files
        <input
          type="file"
          multiple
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
          placeholder="https:// web page"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
        <button className="icon" aria-label="Add web page" disabled={Boolean(busy)}>
          <Link size={15} />
        </button>
      </form>
      {busy && <p className="small" role="status">{busy}</p>}
      {problems.map((p) => <p key={p} className="error small" role="alert">{p}</p>)}
    </section>
  );
}
