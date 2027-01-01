import { Check, ChevronRight, Copy, LoaderCircle, Square, TriangleAlert, Volume2 } from "lucide-react";
import { useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Message, Source, Step } from "./api";
import { Logo } from "./Logo";
import { speechParts, useReadAloud } from "./speech";

export type ShowSources = (sources: Source[], active: number) => void;

function Steps({ steps, live = false }: { steps: Step[]; live?: boolean }) {
  const list = (
    <ol className="steps">
      {steps.map((s, i) => (
        <li key={i}>
          <Check size={15} aria-hidden />
          <span>{s.title}{s.detail && <small>{s.detail}</small>}</span>
        </li>
      ))}
      {live && (
        <li role="status"><LoaderCircle size={15} className="spin" aria-hidden /><span>Working</span></li>
      )}
    </ol>
  );
  if (live) return list;
  return (
    <details className="trace">
      <summary>
        <ChevronRight size={15} aria-hidden /> Steps taken: {steps.length}
      </summary>
      {list}
    </details>
  );
}

type Node = { type: string; value?: string; url?: string; children?: Node[] };
const CITE = "#source-";

/** Markdown plugin that turns [1] into a link to source 1. Code is left alone. */
function remarkCitations(numbers: Set<number>) {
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
        return { type: "link", url: CITE + part, children: [{ type: "text", value: part }] };
      });
    });
  };
  return visit;
}

function Prose({ text, sources, onShow }: { text: string; sources: Source[]; onShow: ShowSources }) {
  return (
    <div className="prose">
      <Markdown
        remarkPlugins={[remarkGfm, [remarkCitations, new Set(sources.map((s) => s.number))]]}
        // An image URL in a malicious document could leak data to another site when it loads.
        disallowedElements={["img"]}
        components={{
          a({ href, children }) {
            if (href?.startsWith(CITE)) {
              const number = Number(href.slice(CITE.length));
              return (
                <button className="cite" aria-label={`Show source ${number}`} onClick={() => onShow(sources, number)}>
                  {children}
                </button>
              );
            }
            return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
          },
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }
  return (
    <button className="copy" onClick={copy}>
      {copied ? <Check size={15} aria-hidden /> : <Copy size={15} aria-hidden />} {copied ? "Copied" : "Copy"}
    </button>
  );
}

export function LiveAnswer({ steps, text }: { steps: Step[]; text: string }) {
  return (
    <article className="answer" aria-busy="true">
      <Logo size={30} />
      <div className="answer-body">
        <Steps steps={steps} live />
        {text && <Prose text={text} sources={[]} onShow={() => {}} />}
      </div>
    </article>
  );
}

export function Answer({ message, onShow }: { message: Message; onShow: ShowSources }) {
  const { content, sources, steps, grounded } = message;
  const body = useRef<HTMLDivElement>(null);
  const voice = useReadAloud();
  // Several passages often come from one file, so list each file once.
  const files = [...new Map(sources.map((s) => [s.source, s])).values()];
  return (
    <article className="answer">
      <Logo size={30} />
      <div className="answer-body">
        {steps.length > 0 && <Steps steps={steps} />}
        {grounded === "no" && (
          <p className="warning">
            <TriangleAlert size={17} aria-hidden /> Some of this may not be supported by your sources. Check it before relying on it.
          </p>
        )}
        <div ref={body}><Prose text={content} sources={sources} onShow={onShow} /></div>
        <div className="answer-foot">
          {files.map((s) => (
            <button key={s.source} className="file" title={s.source} onClick={() => onShow(sources, s.number)}>
              {s.source}
            </button>
          ))}
          <CopyButton text={content} />
          {voice.supported && (
            <button
              className="copy"
              onClick={() => (voice.speaking ? voice.stop() : voice.speak(speechParts(body.current!)))}
            >
              {voice.speaking ? <Square size={14} aria-hidden /> : <Volume2 size={15} aria-hidden />}
              {voice.speaking ? "Stop" : "Listen"}
            </button>
          )}
        </div>
      </div>
    </article>
  );
}
