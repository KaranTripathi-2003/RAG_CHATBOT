import { useEffect, useRef, useState } from "react";

// TypeScript has no types for speech recognition because it is not a finished standard.
type Result = { 0: { transcript: string } };
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: { results: ArrayLike<Result> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  abort(): void;
}
type Browser = Window & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};

const PROBLEMS: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it in your browser's site settings.",
  "service-not-allowed": "Voice input is turned off in this browser.",
  "audio-capture": "No microphone was found.",
  network: "Voice input needs an internet connection.",
  "language-not-supported": "Voice input does not support your browser's language.",
};

/** Turns speech into text. `onText` gets everything heard so far, each time more is understood. */
export function useVoiceInput(onText: (text: string) => void) {
  const [listening, setListening] = useState(false);
  const [problem, setProblem] = useState("");
  const active = useRef<Recognition | null>(null);
  const Engine = (window as Browser).SpeechRecognition ?? (window as Browser).webkitSpeechRecognition;

  function stop() {
    const recognition = active.current;
    active.current = null;
    setListening(false);
    if (recognition) {
      recognition.onresult = null; // late results must not refill a question already sent
      recognition.abort();
    }
  }

  function start() {
    if (!Engine) return;
    window.speechSynthesis?.cancel(); // or the microphone would hear the answer being read
    const recognition = new Engine();
    recognition.lang = navigator.language;
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.onresult = ({ results }) =>
      onText(Array.from(results, (r) => r[0].transcript.trim()).join(" "));
    recognition.onerror = ({ error }) => setProblem(PROBLEMS[error] ?? "");
    recognition.onend = () => {
      if (active.current === recognition) stop(); // the browser stops by itself after a silence
    };
    active.current = recognition;
    setProblem("");
    setListening(true);
    recognition.start();
  }

  useEffect(() => stop, []);
  return { supported: Boolean(Engine), listening, problem, start, stop };
}

/** The words of a rendered answer, in short pieces because Chrome cuts off long ones. */
export function speechParts(element: HTMLElement): string[] {
  const copy = element.cloneNode(true) as HTMLElement;
  copy.querySelectorAll(".cite, pre").forEach((e) => e.remove());
  const blocks = [...copy.querySelectorAll("p, li, h1, h2, h3, h4, tr")]
    // A list item can contain paragraphs, so read only the innermost blocks.
    .filter((e) => !e.querySelector("p, li"))
    .map((e) =>
      e.tagName === "TR" ? [...e.children].map((c) => c.textContent).join(", ") : e.textContent,
    );
  return blocks.flatMap((text) => text!.match(/[^.!?]+(?:[.!?]+(?!\s)[^.!?]+)*[.!?]*/g) ?? [])
    .map((text) => text.trim())
    .filter(Boolean);
}

/** Reads text aloud. Starting one answer stops any other. */
export function useReadAloud() {
  const [speaking, setSpeaking] = useState(false);
  const current = useRef<object | null>(null); // identifies this reading, if it is still going
  const synth = window.speechSynthesis as SpeechSynthesis | undefined;

  function stop() {
    if (current.current) synth?.cancel();
    current.current = null;
    setSpeaking(false);
  }

  function speak(parts: string[]) {
    if (!synth || !parts.length) return;
    synth.cancel();
    const reading = {};
    current.current = reading;
    const finished = () => {
      if (current.current !== reading) return; // a late event from a reading already stopped
      current.current = null;
      setSpeaking(false);
    };
    parts.forEach((text, i) => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.onerror = finished; // also fires when another answer cancels this one
      if (i === parts.length - 1) utterance.onend = finished;
      synth.speak(utterance);
    });
    setSpeaking(true);
  }

  useEffect(() => stop, []);
  return { supported: Boolean(synth), speaking, speak, stop };
}
