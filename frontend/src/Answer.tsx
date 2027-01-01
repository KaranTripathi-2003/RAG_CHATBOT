import { Check, ChevronRight, LoaderCircle, TriangleAlert } from "lucide-react";
import { useId, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Message, Source, Step } from "./api";

export function Steps({ steps, live = false }: { steps: Step[]; live?: boolean }) {
  if (!steps.length && !live) return null;
  const list = (
    <ol className="steps">
      {steps.map((s, i) => (
        <li key={i}>
          <Check size={14} aria-hidden />
          <span>{s.title}{s.detail && <small>{s.detail}</small>}</span>
        </li>
      ))}
      {live && (
        <li role="status"><LoaderCircle size={14} className="spin" aria-hidden /><span>Working…</span></li>
      )}
    </ol>
  );
  if (live) return list;
  return (
    <details className="trace">
      <summary><ChevronRight size={14} aria-hidden /> How I found this · {steps.length} steps</summary>
      {list}
    </details>
  );
}

type Node = { type: string; value?: string; url?: string; children?: Node[] };

/** Markdown plugin that turns [1] into a link to source 1. Code is left alone. */
function remarkCitations({ numbers, prefix }: { numbers: Set<number>; prefix: string }) {
  const visit = (node: Node) => {
    if (node.type === "link" || !node.children) return;
    node.children = node.children.flatMap((child) => {
      if (child.type !== "text") {
        visit(child);
        return [child];
      }
      // split() with a capture group puts the captured numbers at the odd positions.
      return child.value!.split(/\[(\d+)\]/).map((part, i): Node => {
        if (i % 2 === 0) return { type: "text", value: part };
        if (!numbers.has(Number(part))) return { type: "text", value: `[${part}]` };
        return { type: "link", url: `#${prefix}${part}`, children: [{ type: "text", value: part }] };
      });
    });
  };
  return visit;
}

function SourceCard({ source, id, active }: { source: Source; id: string; active: boolean }) {
  const link = source.url && /^https?:\/\//.test(source.url) ? source.url : null;
  return (
    <li id={id} className={active ? "source active" : "source"}>
      <span className="cite">{source.number}</span>
      <div>
        <strong>
          {link ? <a href={link} target="_blank" rel="noreferrer">{source.source}</a> : source.source}
        </strong>
        <span className="muted small">
          {source.page ? ` Page ${source.page}` : ""}{source.web ? " From the web" : ""}
        </span>
        <p>{source.snippet}</p>
      </div>
    </li>
  );
}

export function Answer({ message }: { message: Message }) {
  const { content, sources, steps, grounded } = message;
  const prefix = `source-${useId()}-`;
  const [active, setActive] = useState<number | null>(null);
  const [open, setOpen] = useState(false);

  function show(number: number) {
    setActive(number);
    setOpen(true);
    // Wait for the list to open before scrolling to an item in it.
    requestAnimationFrame(() =>
      document.getElementById(prefix + number)?.scrollIntoView({ block: "nearest", behavior: "smooth" }),
    );
  }

  return (
    <article className="answer">
      <Steps steps={steps} />
      {grounded === "no" && (
        <p className="warning">
          <TriangleAlert size={16} aria-hidden /> Some of this may not be supported by your sources. Check it before relying on it.
        </p>
      )}
      <Markdown
        remarkPlugins={[
          remarkGfm,
          [remarkCitations, { numbers: new Set(sources.map((s) => s.number)), prefix }],
        ]}
        // An image URL in a malicious document could leak data to another site when it loads.
        disallowedElements={["img"]}
        components={{
          a({ href, children }) {
            if (href?.startsWith(`#${prefix}`)) {
              const number = Number(href.slice(prefix.length + 1));
              return (
                <button className="cite" aria-label={`Show source ${number}`} onClick={() => show(number)}>
                  {children}
                </button>
              );
            }
            return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
          },
        }}
      >
        {content}
      </Markdown>
      {sources.length > 0 && (
        <details className="sources" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
          <summary><ChevronRight size={14} aria-hidden /> Sources · {sources.length}</summary>
          <ul>
            {sources.map((s) => (
              <SourceCard key={s.number} source={s} id={prefix + s.number} active={s.number === active} />
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}
