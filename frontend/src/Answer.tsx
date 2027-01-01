import { Check, ChevronRight, Copy, CornerDownRight, LoaderCircle, Square, TriangleAlert, Volume2 } from "lucide-react";
import { memo, useCallback, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Message, Source, Step } from "./api";
import { Logo } from "./Logo";
import { Passage, PASSAGE_WIDTH, type Opened } from "./Passage";
import { speechParts, useReadAloud } from "./speech";

type Show = (number: number, button: HTMLElement) => void;
const NO_SOURCES: Source[] = [];
const nothing = () => {};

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

// Memoized so that opening a passage does not rebuild the button that was just clicked.
const Prose = memo(function Prose({ text, sources, onShow }: { text: string; sources: Source[]; onShow: Show }) {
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
                <button className="cite" aria-label={`Show source ${number}`} onClick={(e) => onShow(number, e.currentTarget)}>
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
});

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
        {text && <Prose text={text} sources={NO_SOURCES} onShow={nothing} />}
      </div>
    </article>
  );
}

type AnswerProps = {
  message: Message;
  onSourceOpened: () => void;
  /** Given for the latest answer only, which then offers what to ask next. */
  onAsk?: (question: string) => void;
};

export function Answer({ message, onSourceOpened, onAsk }: AnswerProps) {
  const { content, sources, steps, grounded, followups } = message;
  const body = useRef<HTMLDivElement>(null);
  const voice = useReadAloud();
  const [opened, setOpened] = useState<Opened | null>(null);
  const close = useCallback(() => setOpened(null), []);

  const show = useCallback<Show>((number, button) => {
    const source = sources.find((s) => s.number === number)!;
    const area = body.current!.getBoundingClientRect();
    const at = button.getBoundingClientRect();
    const left = Math.max(0, Math.min(at.left - area.left - 16, area.width - PASSAGE_WIDTH));
    const next = { source, top: at.bottom - area.top + 8, left };
    // A second click on the same citation closes it.
    setOpened((old) => (old && old.top === next.top && old.left === next.left ? null : next));
    onSourceOpened();
  }, [sources, onSourceOpened]);

  return (
    <article className="answer">
      <Logo size={30} />
      <div className="answer-body">
        {steps.length > 0 && <Steps steps={steps} />}
        {grounded === "no" && (
          <p className="warning">
            <TriangleAlert size={17} aria-hidden /> Some of this may not be supported by your documents. Check it before relying on it.
          </p>
        )}
        <div className="answer-text">
          <div ref={body}><Prose text={content} sources={sources} onShow={show} /></div>
          {opened && <Passage opened={opened} onClose={close} />}
        </div>
        <div className="answer-foot">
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
        {onAsk && followups.length > 0 && (
          <ul className="followups" aria-label="Ask next">
            {followups.map((q) => (
              <li key={q}>
                <button onClick={() => onAsk(q)}><CornerDownRight size={15} aria-hidden /> {q}</button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </article>
  );
}
