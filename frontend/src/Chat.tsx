import { ArrowUp, Globe, Square } from "lucide-react";
import { useEffect, useRef, type SubmitEvent } from "react";
import type { Message } from "./api";
import { Answer, Steps } from "./Answer";
import type { Pending } from "./Workspace";

type Props = {
  messages: Message[] | undefined; // undefined while loading
  pending: Pending | undefined;
  draft: string;
  setDraft: (text: string) => void;
  send: (question: string) => void;
  error: string;
  notice: string;
  hasDocs: boolean;
  scopeCount: number;
  webAvailable: boolean;
  allowWeb: boolean;
  setAllowWeb: (on: boolean) => void;
};

const SUGGESTIONS = ["Summarize my documents", "What are the key terms I should know?"];

export function Chat(props: Props) {
  const { messages, pending, draft, setDraft, send, error, notice } = props;
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);

  useEffect(() => {
    const el = scroller.current;
    if (el && follow.current) el.scrollTop = el.scrollHeight;
  }, [messages, pending, error]);

  function submit(event?: SubmitEvent) {
    event?.preventDefault();
    const question = draft.trim();
    if (!question || pending || !messages) return;
    follow.current = true;
    setDraft("");
    send(question);
  }

  const empty = messages?.length === 0 && !pending;
  return (
    <main className="chat">
      <div
        className="messages"
        ref={scroller}
        onScroll={(e) => {
          // Stop following once the user scrolls up to read.
          const el = e.currentTarget;
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        }}
      >
        <div className="column">
          {notice && <p className="notice">{notice}</p>}
          {empty && (
            <div className="welcome">
              <h2>What would you like to know?</h2>
              {props.hasDocs ? (
                <div className="suggestions">
                  {SUGGESTIONS.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}
                </div>
              ) : (
                <p className="muted">Upload a file or add a web page from the sidebar to start.</p>
              )}
            </div>
          )}
          {messages?.map((m, i) =>
            m.role === "user"
              ? <div key={i} className="question">{m.content}</div>
              : <Answer key={i} message={m} />,
          )}
          {pending && (
            <>
              <div className="question">{pending.question}</div>
              <div className="answer" aria-busy="true">
                <Steps steps={pending.steps} live />
                {pending.text && <div className="streaming">{pending.text}</div>}
              </div>
            </>
          )}
          {error && <p className="error" role="alert">{error}</p>}
        </div>
      </div>
      <form className="composer column" onSubmit={submit}>
        <textarea
          aria-label="Your question"
          placeholder="Ask about your documents"
          rows={2}
          maxLength={4000}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        <div className="composer-bar">
          {props.webAvailable && (
            <label className="web-toggle" title="Questions may be sent to a public search engine">
              <input
                type="checkbox"
                checked={props.allowWeb}
                onChange={(e) => props.setAllowWeb(e.target.checked)}
              />
              <Globe size={15} /> Allow web search
            </label>
          )}
          {props.scopeCount > 0 && (
            <span className="muted small">
              {props.scopeCount === 1 ? "1 document" : `${props.scopeCount} documents`} selected
            </span>
          )}
          {pending ? (
            <button type="button" className="send" aria-label="Stop" onClick={() => pending.controller.abort()}>
              <Square size={14} />
            </button>
          ) : (
            <button className="send" aria-label="Send" disabled={!draft.trim() || !messages}>
              <ArrowUp size={18} />
            </button>
          )}
        </div>
      </form>
    </main>
  );
}
