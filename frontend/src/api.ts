export type Step = { node: string; title: string; detail: string };
export type Source = {
  number: number;
  source: string;
  page: number | null;
  url: string | null;
  web: boolean;
  snippet: string;
};
export type Grounded = "yes" | "no" | "unchecked" | null;
export type Message = {
  role: "user" | "assistant";
  content: string;
  sources: Source[];
  steps: Step[];
  grounded: Grounded;
  followups: string[];
};
export type Session = { session_id: string; title: string; created_at: string };
export type Doc = { doc_id: string; name: string; kind: "file" | "url"; chunks: number; summary: string | null; questions: string[] };
export type Card = { id: number; question: string; source: string; review: boolean };
export type Marked = {
  result: "right" | "partly" | "wrong";
  feedback: string;
  answer: string;
  passage: string;
  page: number | null;
};
export type Memory = { id: number; text: string };
export type User = { id: number; username: string; email: string };
export type Health = { llm_configured: boolean; web_search: boolean };

export type AgentEvent =
  | ({ type: "step" } & Step)
  | { type: "token"; text: string }
  | { type: "reset" }
  | { type: "final"; answer: string; sources: Source[]; steps: Step[]; grounded: Grounded; followups: string[] }
  | { type: "error"; message: string };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

const TOKEN_KEY = "ask-my-notes-token";
export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const setToken = (token: string | null) =>
  token ? localStorage.setItem(TOKEN_KEY, token) : localStorage.removeItem(TOKEN_KEY);

async function errorMessage(response: Response): Promise<string> {
  const body = await response.json().catch(() => null);
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  // FastAPI validation errors are a list of { loc, msg }.
  if (Array.isArray(detail)) {
    return detail.map((d) => `${d.loc?.at(-1) ?? "input"}: ${d.msg}`).join(". ");
  }
  return response.status >= 500
    ? "Can't reach the server. Check that the backend is running."
    : `Request failed (${response.status})`;
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (typeof init.body === "string") headers.set("Content-Type", "application/json");
  const response = await fetch(`/api${path}`, { ...init, headers });
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response));
  return response;
}

const json = async <T>(path: string, init?: RequestInit): Promise<T> =>
  (await request(path, init)).json();
const post = <T>(path: string, body?: unknown) =>
  json<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

type Token = { access_token: string };

export const api = {
  login: (username: string, password: string) =>
    post<Token>("/auth/login", { username, password }),
  signup: (username: string, email: string, password: string) =>
    post<Token>("/auth/signup", { username, email, password }),
  me: () => json<User>("/auth/me"),
  health: () => json<Health>("/health"),
  sessions: () => json<Session[]>("/sessions"),
  createSession: () => post<{ session_id: string }>("/sessions/create"),
  deleteSession: (id: string) => json(`/sessions/${id}`, { method: "DELETE" }),
  messages: (id: string) => json<Message[]>(`/sessions/${id}/messages`),
  documents: () => json<Doc[]>("/documents"),
  deleteDocument: (id: string) => json(`/documents/${id}`, { method: "DELETE" }),
  studyProgress: () => json<{ right: number; review: number }>("/study"),
  startRound: (doc_ids: string[] | null) => post<{ cards: Card[] }>("/study/rounds", { doc_ids }),
  markAnswer: (id: number, answer: string, practice: boolean) =>
    post<Marked>(`/study/cards/${id}/answer`, { answer, practice }),
  memories: () => json<Memory[]>("/memories"),
  deleteMemory: (id: number) => json(`/memories/${id}`, { method: "DELETE" }),
  overview: (id: string) => post(`/documents/${id}/overview`),
  addUrl: (url: string) => post<{ doc_id: string }>("/ingest/url", { url }),
  upload: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return json<{ doc_id: string }>("/ingest", { method: "POST", body });
  },
};

/** Split a server-sent event stream into parsed events, whatever the network chunk sizes. */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<AgentEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop()!;
      for (const event of events) {
        if (event.startsWith("data: ")) yield JSON.parse(event.slice(6));
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export async function* ask(
  query: { question: string; session_id: string; doc_ids: string[] | null; allow_web: boolean; deep: boolean },
  signal: AbortSignal,
): AsyncGenerator<AgentEvent> {
  const response = await request("/query/stream", {
    method: "POST",
    body: JSON.stringify(query),
    signal,
  });
  yield* readEvents(response.body!);
}
