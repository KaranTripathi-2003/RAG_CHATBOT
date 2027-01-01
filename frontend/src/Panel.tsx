import { Compass, X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import type { Source } from "./api";

export type Tab = "documents" | "sources" | "guide";
/** The sources on show, and which one was clicked. */
export type Shown = { sources: Source[]; active: number | null };

type Props = {
  open: boolean;
  tab: Tab;
  setTab: (tab: Tab) => void;
  onClose: () => void;
  docCount: number;
  shown: Shown;
  guide: ReactNode;
  children: ReactNode; // the document library
};

export function Panel({ open, tab, setTab, onClose, docCount, shown, guide, children }: Props) {
  // Hidden rather than removed, so uploads keep their progress while the panel is closed.
  return (
    <aside className="panel" aria-label="Documents and sources" hidden={!open}>
      <div className="panel-top">
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === "documents"} onClick={() => setTab("documents")}>
            Documents <span>{docCount}</span>
          </button>
          <button role="tab" aria-selected={tab === "sources"} onClick={() => setTab("sources")}>
            Sources <span>{shown.sources.length}</span>
          </button>
          <button
            role="tab"
            aria-selected={tab === "guide"}
            aria-label="Guide"
            title="How to use this app"
            onClick={() => setTab("guide")}
          >
            <Compass size={18} aria-hidden />
          </button>
        </div>
        <button className="icon" aria-label="Close panel" onClick={onClose}><X size={18} /></button>
      </div>
      <div className="panel-body" role="tabpanel" hidden={tab !== "documents"}>{children}</div>
      <div className="panel-body" role="tabpanel" hidden={tab !== "sources"}>
        <SourceList shown={shown} />
      </div>
      {/* Only present while visible, so its animation starts when the user opens it */}
      {open && tab === "guide" && <div className="panel-body" role="tabpanel">{guide}</div>}
    </aside>
  );
}

function SourceList({ shown }: { shown: Shown }) {
  const activeRef = useRef<HTMLLIElement>(null);
  useEffect(() => {
    activeRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [shown]);

  if (!shown.sources.length) {
    return <p className="hint">Click a numbered citation in an answer to read the passage behind it.</p>;
  }
  return (
    <ul className="sources">
      {shown.sources.map((s) => {
        const active = s.number === shown.active;
        const link = s.url && /^https?:\/\//.test(s.url) ? s.url : null;
        return (
          <li key={s.number} ref={active ? activeRef : undefined} className={active ? "source active" : "source"}>
            <div className="source-top">
              <span className="cite">{s.number}</span>
              <strong>
                {link ? <a href={link} target="_blank" rel="noreferrer">{s.source}</a> : s.source}
              </strong>
            </div>
            {(s.page || s.web) && <small>{s.page ? `Page ${s.page}` : "From the web"}</small>}
            <p>{s.snippet}</p>
          </li>
        );
      })}
    </ul>
  );
}
