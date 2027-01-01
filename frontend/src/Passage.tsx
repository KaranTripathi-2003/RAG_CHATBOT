import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import type { Source } from "./api";

/** Which citation was clicked, and where to show its passage, relative to the answer text. */
export type Opened = { source: Source; top: number; left: number };
export const PASSAGE_WIDTH = 360;

export function Passage({ opened, onClose }: { opened: Opened; onClose: () => void }) {
  const { source, top, left } = opened;
  const card = useRef<HTMLDivElement>(null);
  const link = source.url && /^https?:\/\//.test(source.url) ? source.url : null;

  useEffect(() => {
    card.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    const onPress = (e: PointerEvent) => {
      const target = e.target as Element;
      // Citation buttons open and close passages themselves.
      if (!card.current?.contains(target) && !target.closest("button.cite")) onClose();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPress);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPress);
    };
  }, [opened, onClose]);

  return (
    <div
      ref={card}
      className="passage"
      role="dialog"
      aria-label={`Source ${source.number}`}
      style={{ top, left, maxWidth: PASSAGE_WIDTH }}
    >
      <strong>
        {link ? <a href={link} target="_blank" rel="noreferrer">{source.source}</a> : source.source}
      </strong>
      {(source.page || source.web) && <small>{source.page ? `Page ${source.page}` : "From the web"}</small>}
      <p>{source.snippet}</p>
      <button className="icon" aria-label="Close passage" onClick={onClose}><X size={15} /></button>
    </div>
  );
}
