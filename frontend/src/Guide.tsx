import {
  Brain, Check, Compass, FileUp, Files, Globe, GraduationCap, ListTree, MessageCircleQuestion, Mic, PanelLeftClose, PenLine, Quote,
  RotateCcw, Scale, Search, ShieldCheck, Shuffle, Telescope, Volume2, type LucideIcon,
} from "lucide-react";
import { useEffect, useState } from "react";

type Props = {
  /** Which of the three first steps the user has really done. */
  done: { added: boolean; asked: boolean; opened: boolean };
  firstDocument: string | undefined;
  onAdd: () => void;
  /** Puts a question in the box for the user to edit or send. */
  onTry: (question: string) => void;
};

export function Guide({ done, firstDocument, onAdd, onTry }: Props) {
  const start = [
    {
      icon: FileUp, title: "Add a document", done: done.added,
      text: "A PDF, Word file, notes or a web page link.",
      action: "Add one", run: onAdd,
    },
    {
      icon: MessageCircleQuestion, title: "Ask a question", done: done.asked,
      text: "Write it the way you would ask a person.",
      action: "Try one", run: () => onTry("What is this document about?"),
    },
    {
      icon: Quote, title: "Check the source", done: done.opened,
      text: "Click a number in an answer to read the passage behind it.",
    },
  ];
  const count = start.filter((s) => s.done).length;
  const next = start.findIndex((s) => !s.done);

  return (
    <div className="guide">
      <header>
        <Compass size={26} aria-hidden />
        <h2>{count === start.length ? "You know the basics" : "Find your way around"}</h2>
        <p>Ask My Notes reads your documents and answers from them, showing where each fact came from.</p>
      </header>

      <section>
        <h3>Get started <span>{count} of {start.length} done</span></h3>
        <ol className="start">
          {start.map((s, i) => (
            <li key={s.title} className={s.done ? "done" : i === next ? "next" : undefined}>
              <span className="badge">
                {s.done ? <Check size={16} aria-label="Done" /> : <s.icon size={16} aria-hidden />}
              </span>
              <div>
                <strong>{s.title}</strong>
                <p>{s.text}</p>
                {i === next && s.run && <button className="link" onClick={s.run}>{s.action}</button>}
              </div>
            </li>
          ))}
        </ol>
      </section>

      <Journey />

      <section>
        <h3>Ask it like this</h3>
        <p>Say how long, what format or which language you want. Pick one to put it in the question box.</p>
        <ul className="prompts">
          {[
            `Summarize ${firstDocument ? `"${firstDocument}"` : "my document"} in 5 bullet points`,
            "Make a table of the key terms and what they mean",
            "Explain the main idea in 2 simple sentences",
            "Give me the 3 most important points in Hindi",
          ].map((q) => <li key={q}><button onClick={() => onTry(q)}>{q}</button></li>)}
        </ul>
      </section>

      <section>
        <h3>What the buttons do</h3>
        <dl className="keys">
          {KEYS.map(({ icon: Icon, name, text }) => (
            <div key={name}><dt><Icon size={17} aria-hidden /> {name}</dt><dd>{text}</dd></div>
          ))}
        </dl>
      </section>
    </div>
  );
}

const KEYS: { icon: LucideIcon; name: string; text: string }[] = [
  { icon: Files, name: "All documents", text: "Tick files in the list to search only those." },
  { icon: Globe, name: "Web search", text: "Turn on to also look online when your documents don't have the answer." },
  { icon: Telescope, name: "Research", text: "Turn on for a big question. It researches each part and writes a report." },
  { icon: GraduationCap, name: "Study", text: "Get quizzed on your documents. What you miss comes back later." },
  { icon: Brain, name: "Memory", text: 'See and delete what it remembers, such as "always answer in Hindi".' },
  { icon: Mic, name: "Microphone", text: "Speak your question instead of typing." },
  { icon: Volume2, name: "Listen", text: "Hear an answer read aloud." },
  { icon: PanelLeftClose, name: "Hide sidebar", text: "Give the chat more room." },
];

type Stop = { icon: LucideIcon; title: string; text: string; detour?: boolean };
const PLAN: Stop = { icon: Compass, title: "Plan", text: "Decides what to look for and where." };
const WRITE: Stop = { icon: PenLine, title: "Write", text: "Answers from those passages only." };

/** The same paths the real agent takes, in backend/agent/graph.py. */
const SCENES: { tab: string; question: string; stops: Stop[]; end: string }[] = [
  {
    tab: "Easy",
    question: "When did the war end?",
    stops: [
      PLAN,
      { icon: Search, title: "Search", text: "Finds passages by meaning and by exact words." },
      { icon: Scale, title: "Judge", text: "Keeps the passages that answer you." },
      WRITE,
      { icon: ShieldCheck, title: "Check", text: "Every claim is in your document." },
    ],
    end: "You get the answer with numbered sources.",
  },
  {
    tab: "Tricky",
    question: "Why did prices rise, and who was hurt most?",
    stops: [
      PLAN,
      { icon: Search, title: "Search", text: "Finds why prices rose." },
      { icon: Scale, title: "Judge", text: "Notices that half the question is still open." },
      { icon: Shuffle, title: "Try other words", text: "Searches again for the missing half.", detour: true },
      WRITE,
      { icon: ShieldCheck, title: "Check", text: "Spots a claim your document never makes." },
      { icon: RotateCcw, title: "Correct itself", text: "Rewrites the answer without that claim.", detour: true },
    ],
    end: "You get both halves, without the claim that wasn't yours.",
  },
  {
    tab: "Not there",
    question: "What is the capital of Mongolia?",
    stops: [
      PLAN,
      { icon: Search, title: "Search", text: "Brings back the closest passages." },
      { icon: Scale, title: "Judge", text: "None of them answer you." },
      { icon: Shuffle, title: "Try other words", text: "Looks again, to be sure.", detour: true },
    ],
    end: "It says it couldn't find it, instead of guessing.",
  },
  {
    tab: "Research",
    question: "Compare these two reports",
    stops: [
      { icon: ListTree, title: "Split it up", text: "Turns your request into smaller questions." },
      { icon: Search, title: "Investigate", text: "Searches and judges, one question at a time." },
      { icon: Scale, title: "Review", text: "Asks itself what is still missing." },
      { icon: Shuffle, title: "Fill the gaps", text: "Goes back to research what it missed.", detour: true },
      { icon: PenLine, title: "Write", text: "Turns what it found into a report." },
      { icon: ShieldCheck, title: "Check", text: "Compares every claim with your documents." },
    ],
    end: "You get a report with numbered sources.",
  },
];

const STOP_MS = 1100;
const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

/** Plays the agent's route one stop at a time. */
function Journey() {
  const [index, setIndex] = useState(0);
  const [reached, setReached] = useState(0); // the stop it is at; past the last one when finished
  const [run, setRun] = useState(0);
  const scene = SCENES[index];
  const total = scene.stops.length;

  useEffect(() => {
    if (reducedMotion()) {
      setReached(total);
      return;
    }
    setReached(0);
    const timers = scene.stops.map((_, i) => setTimeout(() => setReached(i + 1), STOP_MS * (i + 1)));
    return () => timers.forEach(clearTimeout);
  }, [scene, total, run]);

  return (
    <section>
      <h3>Watch it think</h3>
      <p>It doesn't just search once. It decides what to do next, as in these examples.</p>
      <div className="scenes" role="group" aria-label="Examples">
        {SCENES.map((s, i) => (
          <button key={s.tab} aria-pressed={i === index} onClick={() => setIndex(i)}>{s.tab}</button>
        ))}
      </div>
      <div className="route">
        <p className="route-question">{scene.question}</p>
        <ol>
          {scene.stops.map((stop, i) => {
            const state = i < reached ? "past" : i === reached ? "now" : "ahead";
            return (
              <li key={`${index}-${i}`} className={stop.detour ? `${state} detour` : state}>
                <span className="badge"><stop.icon size={15} aria-hidden /></span>
                <div><strong>{stop.title}</strong><p>{stop.text}</p></div>
              </li>
            );
          })}
        </ol>
        <p className={reached === total ? "route-end shown" : "route-end"}>
          <Check size={16} aria-hidden /> {scene.end}
        </p>
      </div>
      <button className="link replay" onClick={() => setRun(run + 1)}>
        <RotateCcw size={14} aria-hidden /> Play again
      </button>
    </section>
  );
}
