import { Compass, X } from "lucide-react";
import type { ReactNode } from "react";

export type Tab = "documents" | "guide";

type Props = {
  open: boolean;
  tab: Tab;
  setTab: (tab: Tab) => void;
  onClose: () => void;
  docCount: number;
  guide: ReactNode;
  children: ReactNode; // the document library
};

export function Panel({ open, tab, setTab, onClose, docCount, guide, children }: Props) {
  // Hidden rather than removed, so uploads keep their progress while the panel is closed.
  return (
    <aside className="panel" aria-label="Documents and guide" hidden={!open}>
      <div className="panel-top">
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === "documents"} onClick={() => setTab("documents")}>
            Documents <span>{docCount}</span>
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
      {/* Only present while visible, so its animation starts when the user opens it */}
      {open && tab === "guide" && <div className="panel-body" role="tabpanel">{guide}</div>}
    </aside>
  );
}
