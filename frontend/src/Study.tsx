import { Check, CircleDashed, GraduationCap, LoaderCircle, RotateCcw, UploadCloud, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Card, type Doc, type Marked } from "./api";

type Props = { docs: Doc[]; openDocuments: () => void };
type Turn = Card & { again: boolean };

const VERDICTS = {
  right: { icon: Check, text: "Right" },
  partly: { icon: CircleDashed, text: "Partly right" },
  wrong: { icon: X, text: "Not yet" },
};

/** A quiz on the user's documents. A missed question returns once more at the end of the round. */
export function Study({ docs, openDocuments }: Props) {
  const [docId, setDocId] = useState("");
  const [progress, setProgress] = useState<{ right: number; review: number } | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [at, setAt] = useState(0);
  const [reply, setReply] = useState("");
  const [marked, setMarked] = useState<Marked | null>(null);
  const [missed, setMissed] = useState<Card[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const turn = turns[at];
  const finished = turns.length > 0 && !turn;
  const asked = turns.filter((t) => !t.again).length;

  useEffect(() => {
    if (turns.length === 0 || finished) api.studyProgress().then(setProgress).catch(() => {});
  }, [turns.length, finished]);

  async function attempt(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  const start = () => attempt(async () => {
    const { cards } = await api.startRound(docId ? [docId] : null);
    setTurns(cards.map((c) => ({ ...c, again: false })));
    setAt(0);
    setMissed([]);
    setMarked(null);
    setReply("");
  });

  const check = (answer: string) => attempt(async () => {
    const result = await api.markAnswer(turn.id, answer, turn.again);
    setMarked(result);
    if (result.result !== "right" && !turn.again) {
      setMissed((old) => [...old, turn]);
      setTurns((old) => [...old, { ...turn, again: true }]);
    }
  });

  function next() {
    setAt(at + 1);
    setMarked(null);
    setReply("");
  }

  const startButton = (text: string) => (
    <button className="button primary" disabled={busy} onClick={start}>
      {busy ? <LoaderCircle size={18} className="spin" aria-hidden /> : <GraduationCap size={18} aria-hidden />}
      {busy ? "Writing your questions" : text}
    </button>
  );

  function content() {
    if (!docs.length) {
      return (
        <>
          <h2>Test yourself on your documents</h2>
          <p>Add a document first, and I will write questions about it.</p>
          <button className="button primary" onClick={openDocuments}>
            <UploadCloud size={18} aria-hidden /> Add documents
          </button>
        </>
      );
    }
    if (finished) {
      const score = asked - missed.length;
      return (
        <>
          <h2>{score === asked ? `All ${asked} right` : `${score} of ${asked} right the first time`}</h2>
          <p>{missed.length ? "These will come back in your next round:" : "Nothing to go over again from this round."}</p>
          {missed.length > 0 && <ul className="missed">{missed.map((c) => <li key={c.id}>{c.question}</li>)}</ul>}
          <div className="study-actions">
            {startButton("Another round")}
            <button className="link" onClick={() => setTurns([])}>Choose another document</button>
          </div>
        </>
      );
    }
    if (!turn) {
      return (
        <>
          <h2>Test yourself on your documents</h2>
          <p>Answer 5 questions in your own words. I mark each one, show you the passage, and bring back what you missed.</p>
          <label className="study-choice">
            Quiz me on
            <select value={docId} onChange={(e) => setDocId(e.target.value)}>
              <option value="">All my documents</option>
              {docs.map((d) => <option key={d.doc_id} value={d.doc_id}>{d.name}</option>)}
            </select>
          </label>
          <div className="study-actions">{startButton("Start the quiz")}</div>
          {progress && progress.right + progress.review > 0 && (
            <p className="study-progress">
              So far you know {progress.right} and have {progress.review} to go over again.
            </p>
          )}
        </>
      );
    }
    const verdict = marked && VERDICTS[marked.result];
    return (
      <>
        <div className="study-top">
          <span>Question {at + 1} of {turns.length}</span>
          {(turn.again || turn.review) && <span className="again"><RotateCcw size={14} aria-hidden /> You missed this before</span>}
        </div>
        <progress max={turns.length} value={at + (marked ? 1 : 0)} aria-label="Progress" />
        <h2>{turn.question}</h2>
        <p>From {turn.source}</p>
        <form
          key={at}
          onSubmit={(e) => {
            e.preventDefault();
            if (reply.trim() && !busy) check(reply.trim());
          }}
        >
          <textarea
            autoFocus
            hidden={marked !== null && !reply.trim()}
            aria-label="Your answer"
            placeholder="Answer in your own words"
            rows={3}
            maxLength={2000}
            readOnly={busy || marked !== null}
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                e.currentTarget.form!.requestSubmit();
              }
            }}
          />
          {!marked && (
            <div className="study-actions">
              <button className="button primary" disabled={busy || !reply.trim()}>
                {busy && <LoaderCircle size={18} className="spin" aria-hidden />} {busy ? "Checking" : "Check my answer"}
              </button>
              <button type="button" className="link" disabled={busy} onClick={() => check("")}>I don't know</button>
            </div>
          )}
        </form>
        {marked && verdict && (
          <div className={`verdict ${marked.result}`} role="status">
            <strong><verdict.icon size={18} aria-hidden /> {verdict.text}</strong>
            {marked.feedback && <p>{marked.feedback}</p>}
            {marked.result !== "right" && <p><b>Answer:</b> {marked.answer}</p>}
            <details>
              <summary>Read the passage{marked.page ? `, page ${marked.page}` : ""}</summary>
              <blockquote>{marked.passage}</blockquote>
            </details>
          </div>
        )}
        {marked && (
          <div className="study-actions">
            <button className="button primary" autoFocus onClick={next}>
              {at + 1 < turns.length ? "Next question" : "See how I did"}
            </button>
          </div>
        )}
      </>
    );
  }

  return (
    <main className="page">
      <div className="column study">
        {content()}
        {error && <p className="alert" role="alert">{error}</p>}
      </div>
    </main>
  );
}
