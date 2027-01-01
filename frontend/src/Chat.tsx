import { ArrowUp, Files, Globe, ListTree, MessageCircleQuestion, Mic, Scale, Square, Telescope, UploadCloud } from "lucide-react";
import { useEffect, useRef, type SubmitEvent } from "react";
import type { Message } from "./api";
import { Answer, LiveAnswer } from "./Answer";
import { useVoiceInput } from "./speech";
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
  starters: string[]; // questions written for the user's own documents
  scopeCount: number;
  webAvailable: boolean;
  allowWeb: boolean;
  setAllowWeb: (on: boolean) => void;
  deep: boolean;
  setDeep: (on: boolean) => void;
  openDocuments: () => void;
  onSourceOpened: () => void;
};

const MAX_QUESTION = 4000; // the server rejects longer ones

const SUGGESTIONS = [
  { icon: Files, text: "Summarize my documents" },
  { icon: ListTree, text: "List the key terms and what they mean" },
  { icon: Scale, text: "Compare the main ideas in my documents" },
];

export function Chat(props: Props) {
  const { messages, pending, draft, setDraft, send, error, notice } = props;
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const typed = useRef(""); // what was in the box before speaking, which speech adds to
  const voice = useVoiceInput((heard) =>
    setDraft([typed.current, heard].filter(Boolean).join(" ").slice(0, MAX_QUESTION)),
  );

  function toggleVoice() {
    if (voice.listening) return voice.stop();
    typed.current = draft.trim();
    voice.start();
  }

  useEffect(() => {
    const el = scroller.current;
    if (el && follow.current) el.scrollTop = el.scrollHeight;
  }, [messages, pending, error]);

  function submit(event?: SubmitEvent) {
    event?.preventDefault();
    const question = draft.trim();
    if (!question || pending || !messages) return;
    voice.stop();
    follow.current = true;
    setDraft("");
    send(question);
  }

  const suggestions = props.starters.length
    ? props.starters.map((text) => ({ icon: MessageCircleQuestion, text }))
    : SUGGESTIONS;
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
        <div className={empty ? "column empty" : "column"}>
          {notice && <p className="warning">{notice}</p>}
          {empty && (
            <div className="welcome">
              <h2>{props.hasDocs ? "What would you like to know?" : "Add something to ask about"}</h2>
              <p>
                {props.hasDocs
                  ? "Answers come from your documents, with a link to every passage used."
                  : "Upload lecture notes, reports or articles, then ask questions in plain language."}
              </p>
              {props.hasDocs ? (
                <div className="suggestions">
                  {suggestions.map(({ icon: Icon, text }) => (
                    <button key={text} onClick={() => send(text)}><Icon size={18} aria-hidden /> {text}</button>
                  ))}
                </div>
              ) : (
                <button className="button primary" onClick={props.openDocuments}>
                  <UploadCloud size={18} aria-hidden /> Add documents
                </button>
              )}
            </div>
          )}
          {messages?.map((m, i) =>
            m.role === "user"
              ? <div key={i} className="question">{m.content}</div>
              : (
                <Answer
                  key={i}
                  message={m}
                  onSourceOpened={props.onSourceOpened}
                  onAsk={i === messages.length - 1 && !pending ? send : undefined}
                />
              ),
          )}
          {pending && (
            <>
              <div className="question">{pending.question}</div>
              <LiveAnswer steps={pending.steps} text={pending.text} />
            </>
          )}
          {error && <p className="alert" role="alert">{error}</p>}
        </div>
      </div>
      <div className="column composer-wrap">
        {voice.problem && <p className="alert voice-problem" role="alert">{voice.problem}</p>}
        <form className="composer" onSubmit={submit}>
          <textarea
            id="question"
            aria-label="Your question"
            placeholder={voice.listening
              ? "Listening. Speak your question"
              : props.deep ? "What should I research and write a report on?" : "Ask a question about your documents"}
            rows={1}
            maxLength={MAX_QUESTION}
            value={draft}
            onChange={(e) => {
              voice.stop(); // or the next words heard would overwrite this edit
              setDraft(e.target.value);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit();
              }
            }}
          />
          <div className="composer-bar">
            <button type="button" className="tool" onClick={props.openDocuments}>
              <Files size={16} aria-hidden />
              {props.scopeCount === 0
                ? "All documents"
                : props.scopeCount === 1 ? "1 document" : `${props.scopeCount} documents`}
            </button>
            {props.webAvailable && (
              <button
                type="button"
                className="tool"
                aria-pressed={props.allowWeb}
                aria-label="Web search"
                title={`Web search is ${props.allowWeb ? "on" : "off"}. When on, questions may be sent to a public search engine.`}
                onClick={() => props.setAllowWeb(!props.allowWeb)}
              >
                <Globe size={16} aria-hidden /> <span>Web search</span>
              </button>
            )}
            <button
              type="button"
              className="tool"
              aria-pressed={props.deep}
              aria-label="Research"
              title="Research the next question in several steps and write a report. Takes a minute or two."
              onClick={() => props.setDeep(!props.deep)}
            >
              <Telescope size={16} aria-hidden /> <span>Research</span>
            </button>
            <span className="spacer" />
            {voice.supported && (
              <button
                type="button"
                className="mic"
                aria-pressed={voice.listening}
                aria-label={voice.listening ? "Stop listening" : "Speak your question"}
                title={voice.listening
                  ? "Stop listening"
                  : "Speak your question. Your browser may send the audio to its speech service."}
                onClick={toggleVoice}
              >
                <Mic size={18} />
              </button>
            )}
            {pending ? (
              <button type="button" className="send" aria-label="Stop" title="Stop" onClick={() => pending.controller.abort()}>
                <Square size={14} fill="currentColor" />
              </button>
            ) : (
              <button className="send" aria-label="Send" title="Send" disabled={!draft.trim() || !messages}>
                <ArrowUp size={19} />
              </button>
            )}
          </div>
        </form>
      </div>
    </main>
  );
}
