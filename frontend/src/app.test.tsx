import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Answer } from "./Answer";
import { readEvents, setToken, type AgentEvent, type Source } from "./api";
import App from "./App";
import { groupByAge } from "./Sidebar";
import { speechParts } from "./speech";

const source: Source = {
  number: 1, source: "bio.pdf", page: 4, url: null, web: false, snippet: "Mitochondria make ATP.",
};

function streamOf(text: string, size: number): ReadableStream<Uint8Array> {
  const bytes = new TextEncoder().encode(text);
  return new ReadableStream({
    start(c) {
      for (let i = 0; i < bytes.length; i += size) c.enqueue(bytes.slice(i, i + size));
      c.close();
    },
  });
}
const sse = (events: AgentEvent[]) => events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");

/** Routes are "METHOD /path". Anything not listed fails the test through a 404. */
function mockApi(routes: Record<string, () => Response>) {
  const defaults: Record<string, () => Response> = {
    "GET /auth/me": () => Response.json({ id: 1, username: "sam", email: "s@x.io" }),
    "GET /health": () => Response.json({ llm_configured: true, web_search: true }),
    "GET /sessions": () => Response.json([]),
    "GET /documents": () => Response.json([{ doc_id: "d1", name: "bio.pdf", kind: "file", chunks: 3, summary: null, questions: [] }]),
    "POST /sessions/create": () => Response.json({ session_id: "s1", title: "New Chat" }),
    "GET /sessions/s1/messages": () => Response.json([]),
  };
  const mock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const route = `${init.method ?? "GET"} ${url.replace("/api", "")}`;
    return ({ ...defaults, ...routes }[route] ?? (() => new Response("{}", { status: 404 })))();
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

beforeEach(() => {
  setToken("token");
  window.innerWidth = 1280; // wide enough for the documents panel to start open
  Element.prototype.scrollIntoView = vi.fn(); // jsdom does not implement it
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

test("reads events split at any byte, including inside a character", async () => {
  const events: AgentEvent[] = [{ type: "token", text: "café 📚" }, { type: "reset" }];
  for (const size of [1, 3, 1000]) {
    const out = [];
    for await (const e of readEvents(streamOf(sse(events), size))) out.push(e);
    expect(out).toEqual(events);
  }
});

test("only real citations become buttons, and images are never loaded", async () => {
  const onSourceOpened = vi.fn();
  render(
    <Answer
      onSourceOpened={onSourceOpened}
      message={{
        role: "assistant", content: "ATP [1][9] and `a[1]` ![x](http://evil.test/a.png)",
        sources: [source], steps: [], grounded: "yes", followups: [],
      }}
    />,
  );
  const cites = screen.getAllByRole("button", { name: /show source/i });
  expect(cites).toHaveLength(1);
  expect(screen.getByText("a[1]").tagName).toBe("CODE");
  expect(screen.getByText(/\[9\]/)).toBeTruthy();
  expect(document.querySelector("img")).toBeNull();
  await userEvent.click(cites[0]);
  expect(onSourceOpened).toHaveBeenCalled();
  expect(screen.getByRole("dialog", { name: "Source 1" }).textContent).toContain("Mitochondria make ATP.");

  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  await userEvent.click(cites[0]);
  await userEvent.click(cites[0]); // a second click closes it
  expect(screen.queryByRole("dialog")).toBeNull();
  await userEvent.click(cites[0]);
  await userEvent.click(document.body);
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("chats are grouped by local day", () => {
  const at = (date: Date) => date.toISOString().replace("Z", "");
  const now = new Date(2027, 0, 10, 12);
  const sessions = [new Date(2027, 0, 10, 0, 5), new Date(2027, 0, 9, 23, 55), new Date(2026, 11, 1)]
    .map((d, i) => ({ session_id: `${i}`, title: `${i}`, created_at: at(d) }));
  expect(groupByAge(sessions, now).map(([name, list]) => [name, list.length])).toEqual([
    ["Today", 1], ["Last 7 days", 1], ["Older", 1],
  ]);
});

test("an unsupported answer shows a warning", () => {
  render(
    <Answer onSourceOpened={() => {}} message={{ role: "assistant", content: "Hm", sources: [], steps: [], grounded: "no", followups: [] }} />,
  );
  expect(screen.getByText(/may not be supported/)).toBeTruthy();
});

test("asks a question in a new chat and shows the corrected answer with its steps", async () => {
  const step = { node: "plan", title: "Planned a document search", detail: "atp" };
  const mock = mockApi({
    "POST /query/stream": () =>
      new Response(streamOf(sse([
        { type: "step", ...step },
        { type: "token", text: "wrong draft" },
        { type: "reset" },
        { type: "token", text: "Mito" },
        { type: "final", answer: "Mitochondria [1].", sources: [source], steps: [step], grounded: "yes", followups: ["What uses ATP?"] },
      ]), 7)),
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("checkbox", { name: "Search only bio.pdf" }));
  await userEvent.type(screen.getByLabelText("Your question"), "What makes ATP?{Enter}");

  await userEvent.click(await screen.findByRole("button", { name: "Show source 1" }));
  expect(screen.getByRole("dialog").textContent).toContain("Page 4");
  expect(screen.getByText("What makes ATP?")).toBeTruthy();
  expect(screen.getByText("Planned a document search")).toBeTruthy();
  expect(screen.queryByText(/wrong draft/)).toBeNull();
  const call = mock.mock.calls.find(([url]) => url === "/api/query/stream")!;
  expect(JSON.parse(call[1]!.body as string)).toEqual({
    question: "What makes ATP?", session_id: "s1", doc_ids: ["d1"], allow_web: false, deep: false,
  });
});

test("a failed question shows the reason and gives the text back", async () => {
  mockApi({
    "POST /query/stream": () =>
      new Response(streamOf(sse([{ type: "error", message: "Rate limit reached" }]), 50)),
  });
  render(<App />);
  await userEvent.type(await screen.findByLabelText("Your question"), "Why?{Enter}");
  expect((await screen.findByRole("alert")).textContent).toBe("Rate limit reached");
  await waitFor(() =>
    expect((screen.getByLabelText("Your question") as HTMLTextAreaElement).value).toBe("Why?"),
  );
});

test("an expired token returns to the login page", async () => {
  mockApi({ "GET /auth/me": () => Response.json({ detail: "expired" }, { status: 401 }) });
  render(<App />);
  expect(await screen.findByRole("button", { name: "Log in" })).toBeTruthy();
  expect(localStorage.length).toBe(0);
});

test("deleting takes two clicks", async () => {
  const mock = mockApi({ "DELETE /documents/d1": () => Response.json({ message: "ok" }) });
  const deletes = () => mock.mock.calls.filter(([, init]) => init?.method === "DELETE").length;
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Delete bio.pdf" }));
  expect(deletes()).toBe(0);
  await userEvent.click(screen.getByRole("button", { name: "Confirm deleting bio.pdf" }));
  expect(deletes()).toBe(1);
});

/** Stands in for the browser's speech recognition. `hear` delivers everything heard so far. */
class FakeRecognition {
  static last: FakeRecognition;
  onresult: ((e: unknown) => void) | null = null;
  onerror: ((e: unknown) => void) | null = null;
  onend: (() => void) | null = null;
  start = vi.fn();
  abort = vi.fn();
  constructor() {
    FakeRecognition.last = this;
  }
  hear(...phrases: string[]) {
    act(() => this.onresult?.({ results: phrases.map((transcript) => [{ transcript }]) }));
  }
}

test("speech is added after typed text, and editing stops listening", async () => {
  mockApi({});
  vi.stubGlobal("webkitSpeechRecognition", FakeRecognition);
  render(<App />);
  const box = (await screen.findByLabelText("Your question")) as HTMLTextAreaElement;
  await userEvent.type(box, "Please");
  await userEvent.click(screen.getByRole("button", { name: "Speak your question" }));
  FakeRecognition.last.hear("explain");
  FakeRecognition.last.hear("explain", " photosynthesis");
  expect(box.value).toBe("Please explain photosynthesis");

  await userEvent.type(box, "!");
  expect(FakeRecognition.last.abort).toHaveBeenCalled();
  FakeRecognition.last.hear("late words");
  expect(box.value).toBe("Please explain photosynthesis!");
});

test("a blocked microphone is explained", async () => {
  mockApi({});
  vi.stubGlobal("webkitSpeechRecognition", FakeRecognition);
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Speak your question" }));
  act(() => {
    FakeRecognition.last.onerror?.({ error: "not-allowed" });
    FakeRecognition.last.onend?.();
  });
  expect(screen.getByRole("alert").textContent).toContain("Microphone access is blocked");
  expect(screen.getByRole("button", { name: "Speak your question" })).toBeTruthy();
});

test("reading aloud skips citations and code, and keeps decimals whole", () => {
  const el = document.createElement("div");
  el.innerHTML =
    "<p>It is 4.5 km<button class='cite'>1</button>. Next one!</p><pre>x = 1</pre>" +
    "<ul><li><p>Item</p></li></ul><table><tr><td>Size</td><td>70S</td></tr></table>";
  expect(speechParts(el)).toEqual(["It is 4.5 km.", "Next one!", "Item", "Size, 70S"]);
});

test("the sidebar can be hidden, and stays hidden after a reload", async () => {
  mockApi({});
  const hidden = () => document.querySelector(".workspace")!.classList.contains("collapsed");
  const first = render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Hide sidebar" }));
  expect(hidden()).toBe(true);
  first.unmount();

  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Show sidebar" }));
  expect(hidden()).toBe(false);
});

test("a new user is pointed to the guide once, and its examples fill the question box", async () => {
  mockApi({});
  const first = render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Show me around" }));
  expect(screen.queryByText("New here?")).toBeNull();
  expect(screen.getByText("1 of 3 done")).toBeTruthy(); // the mock account has a document

  await userEvent.click(screen.getByRole("button", { name: 'Summarize "bio.pdf" in 5 bullet points' }));
  const box = screen.getByLabelText("Your question") as HTMLTextAreaElement;
  expect(box.value).toBe('Summarize "bio.pdf" in 5 bullet points');
  await waitFor(() => expect(document.activeElement).toBe(box));

  first.unmount();
  render(<App />);
  await screen.findByRole("checkbox", { name: "Search only bio.pdf" });
  expect(screen.queryByText("New here?")).toBeNull();
});

test("someone who already has chats is not treated as new", async () => {
  const chat = { session_id: "s1", title: "Old chat", created_at: "2026-01-01T00:00:00" };
  mockApi({ "GET /sessions": () => Response.json([chat]) });
  render(<App />);
  await screen.findByText("Old chat");
  expect(screen.queryByText("New here?")).toBeNull();
});

test("a new document introduces itself, and its questions can be asked", async () => {
  let doc = { doc_id: "d1", name: "bio.pdf", kind: "file", chunks: 3, summary: null as string | null, questions: [] as string[] };
  const mock = mockApi({
    "GET /documents": () => Response.json([doc]),
    "POST /ingest": () => Response.json({ doc_id: "d1" }),
    "POST /documents/d1/overview": () => {
      doc = { ...doc, summary: "How cells get energy.", questions: ["What makes ATP?"] };
      return Response.json({});
    },
    "POST /query/stream": () => new Response(streamOf(sse([
      { type: "final", answer: "Mitochondria.", sources: [], steps: [], grounded: "yes", followups: ["What uses ATP?"] },
    ]), 50)),
  });
  render(<App />);
  await userEvent.upload(await screen.findByLabelText("Choose files to upload"), new File(["x"], "bio.pdf"));
  await screen.findByText("How cells get energy.");
  // Offered in the panel and on the empty chat.
  const offers = screen.getAllByRole("button", { name: "What makes ATP?" });
  expect(offers).toHaveLength(2);
  await userEvent.click(offers[1]);

  await userEvent.click(await screen.findByRole("button", { name: "What uses ATP?" }));
  await waitFor(() => {
    const asked = mock.mock.calls.filter(([url]) => url === "/api/query/stream");
    expect(asked.map(([, init]) => JSON.parse(init!.body as string).question))
      .toEqual(["What makes ATP?", "What uses ATP?"]);
  });
});

test("research is used for one question, then turns itself off", async () => {
  const mock = mockApi({
    "POST /query/stream": () => new Response(streamOf(sse([
      { type: "final", answer: "Report.", sources: [], steps: [], grounded: "yes", followups: [] },
    ]), 50)),
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Research" }));
  await userEvent.type(screen.getByLabelText("Your question"), "Compare them{Enter}");
  await screen.findByText("Report.");
  const sent = mock.mock.calls.find(([url]) => url === "/api/query/stream")![1]!;
  expect(JSON.parse(sent.body as string).deep).toBe(true);
  expect(screen.getByRole("button", { name: "Research" }).getAttribute("aria-pressed")).toBe("false");
});

test("memories can be read and deleted, and an example starts a chat", async () => {
  const mock = mockApi({
    "GET /memories": () => Response.json([{ id: 7, text: "Prefers short answers" }]),
    "DELETE /memories/7": () => Response.json({}),
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Memory" }));
  await screen.findByText("Prefers short answers");
  const remove = () => screen.getByRole("button", { name: /Prefers short answers/ });
  await userEvent.click(remove());
  await userEvent.click(remove()); // the first click only asks to confirm
  await waitFor(() => expect(screen.queryByText("Prefers short answers")).toBeNull());
  expect(mock.mock.calls.some(([url, init]) => url === "/api/memories/7" && init?.method === "DELETE")).toBe(true);

  await userEvent.click(screen.getByRole("button", { name: "Always answer me in Hindi" }));
  expect((screen.getByLabelText("Your question") as HTMLTextAreaElement).value).toBe("Always answer me in Hindi");
});

test("a quiz marks answers and asks a missed question again", async () => {
  const mock = mockApi({
    "GET /study": () => Response.json({ right: 0, review: 0 }),
    "POST /study/rounds": () => Response.json({ cards: [
      { id: 1, question: "What makes ATP?", source: "bio.pdf", review: false },
      { id: 2, question: "What builds proteins?", source: "bio.pdf", review: false },
    ] }),
    "POST /study/cards/1/answer": () => Response.json({ result: "wrong", feedback: "", answer: "Mitochondria", passage: "Mitochondria make ATP.", page: 4 }),
    "POST /study/cards/2/answer": () => Response.json({ result: "right", feedback: "Well done.", answer: "Ribosomes", passage: "…", page: null }),
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Study" }));
  await userEvent.click(await screen.findByRole("button", { name: "Start the quiz" }));
  await screen.findByRole("heading", { name: "What makes ATP?" });
  await userEvent.click(screen.getByRole("button", { name: "I don't know" }));
  expect((await screen.findByRole("status")).textContent).toContain("Answer: Mitochondria");

  await userEvent.click(screen.getByRole("button", { name: "Next question" }));
  await userEvent.type(screen.getByLabelText("Your answer"), "ribosomes{Enter}");
  await screen.findByText("Well done.");
  await userEvent.click(screen.getByRole("button", { name: "Next question" }));
  await screen.findByRole("heading", { name: "What makes ATP?" });
  await userEvent.click(screen.getByRole("button", { name: "I don't know" }));
  await userEvent.click(await screen.findByRole("button", { name: "See how I did" }));
  await screen.findByText("1 of 2 right the first time");
  const sent = mock.mock.calls.filter(([url]) => url.startsWith("/api/study/cards")).map(([, init]) => JSON.parse(init!.body as string));
  expect(sent.map((s) => s.practice)).toEqual([false, false, true]);
});
