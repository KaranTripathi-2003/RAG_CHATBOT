import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Answer } from "./Answer";
import { readEvents, setToken, type AgentEvent, type Source } from "./api";
import App from "./App";
import { groupByAge } from "./Sidebar";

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
    "GET /documents": () => Response.json([{ doc_id: "d1", name: "bio.pdf", kind: "file", chunks: 3 }]),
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
  const onShow = vi.fn();
  render(
    <Answer
      onShow={onShow}
      message={{
        role: "assistant", content: "ATP [1][9] and `a[1]` ![x](http://evil.test/a.png)",
        sources: [source], steps: [], grounded: "yes",
      }}
    />,
  );
  const cites = screen.getAllByRole("button", { name: /show source/i });
  expect(cites).toHaveLength(1);
  expect(screen.getByText("a[1]").tagName).toBe("CODE");
  expect(screen.getByText(/\[9\]/)).toBeTruthy();
  expect(document.querySelector("img")).toBeNull();
  await userEvent.click(cites[0]);
  expect(onShow).toHaveBeenCalledWith([source], 1);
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
    <Answer onShow={() => {}} message={{ role: "assistant", content: "Hm", sources: [], steps: [], grounded: "no" }} />,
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
        { type: "final", answer: "Mitochondria [1].", sources: [source], steps: [step], grounded: "yes" },
      ]), 7)),
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("checkbox", { name: "Search only bio.pdf" }));
  await userEvent.type(screen.getByLabelText("Your question"), "What makes ATP?{Enter}");

  await userEvent.click(await screen.findByRole("button", { name: "Show source 1" }));
  expect(document.querySelector(".source.active")?.textContent).toContain("Page 4");
  expect(screen.getByText("What makes ATP?")).toBeTruthy();
  expect(screen.getByText("Planned a document search")).toBeTruthy();
  expect(screen.queryByText(/wrong draft/)).toBeNull();
  const call = mock.mock.calls.find(([url]) => url === "/api/query/stream")!;
  expect(JSON.parse(call[1]!.body as string)).toEqual({
    question: "What makes ATP?", session_id: "s1", doc_ids: ["d1"], allow_web: false,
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
