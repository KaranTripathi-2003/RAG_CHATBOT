import { LogOut, Menu, MessageSquare, Plus, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError, api, ask, type Doc, type Health, type Message, type Session, type Step, type User,
} from "./api";
import { Chat } from "./Chat";
import { DeleteButton } from "./DeleteButton";
import { Library } from "./Library";

/** A question being answered. Kept per chat, so switching chats does not lose the answer. */
export type Pending = { question: string; steps: Step[]; text: string; controller: AbortController };

export function Workspace({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [messages, setMessages] = useState<Record<string, Message[]>>({});
  const [pending, setPending] = useState<Record<string, Pending>>({});
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [docs, setDocs] = useState<Doc[]>([]);
  const [scope, setScope] = useState<Set<string>>(new Set());
  const [health, setHealth] = useState<Health | null>(null);
  const [allowWeb, setAllowWeb] = useState(false);
  const [error, setError] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const controllers = useRef(new Set<AbortController>());

  const fail = useCallback(
    (e: unknown) => {
      if (e instanceof ApiError && e.status === 401) onLogout();
      else setError((e as Error).message);
    },
    [onLogout],
  );

  const refreshSessions = useCallback(() => api.sessions().then(setSessions).catch(fail), [fail]);
  const refreshDocs = useCallback(async () => {
    try {
      const list = await api.documents();
      setDocs(list);
      // Forget deleted documents, or the search would stay limited to something that is gone.
      setScope((old) => new Set(list.map((d) => d.doc_id).filter((id) => old.has(id))));
    } catch (e) {
      fail(e);
    }
  }, [fail]);

  useEffect(() => {
    refreshSessions();
    refreshDocs();
    api.health().then(setHealth).catch(fail);
  }, [refreshSessions, refreshDocs, fail]);

  useEffect(() => {
    const active = controllers.current;
    return () => active.forEach((c) => c.abort());
  }, []);

  // Loaded once per chat. A new chat starts as [], so a slow load can't overwrite its first answer.
  const loaded = current === null || messages[current] !== undefined;
  useEffect(() => {
    if (loaded) return;
    api.messages(current)
      .then((list) => setMessages((old) => ({ ...old, [current]: list })))
      .catch(fail);
  }, [current, loaded, fail]);

  function open(id: string | null) {
    setCurrent(id);
    setError("");
    setMenuOpen(false);
  }

  async function send(question: string) {
    setError("");
    let id = current;
    const controller = new AbortController();
    try {
      if (!id) {
        id = (await api.createSession()).session_id;
        setMessages((old) => ({ ...old, [id!]: [] }));
        setCurrent(id);
      }
    } catch (e) {
      setDrafts((old) => ({ ...old, new: question }));
      return fail(e);
    }
    const key = id;
    const update = (change: (p: Pending) => Partial<Pending>) =>
      setPending((old) => (old[key] ? { ...old, [key]: { ...old[key], ...change(old[key]) } } : old));

    const clearPending = () => setPending(({ [key]: _, ...rest }) => rest);

    controllers.current.add(controller);
    setPending((old) => ({ ...old, [key]: { question, steps: [], text: "", controller } }));
    try {
      let finished = false;
      const query = {
        question, session_id: key, doc_ids: scope.size ? [...scope] : null, allow_web: allowWeb,
      };
      for await (const event of ask(query, controller.signal)) {
        if (event.type === "step") {
          const { node, title, detail } = event;
          update((p) => ({ steps: [...p.steps, { node, title, detail }] }));
        } else if (event.type === "token") update((p) => ({ text: p.text + event.text }));
        else if (event.type === "reset") update(() => ({ text: "" }));
        else if (event.type === "error") throw new Error(event.message);
        else {
          finished = true;
          const { answer, sources, steps, grounded } = event;
          clearPending(); // in the same render as the saved answer, so nothing shows twice
          setMessages((old) => ({
            ...old,
            [key]: [
              ...(old[key] ?? []),
              { role: "user", content: question, sources: [], steps: [], grounded: null },
              { role: "assistant", content: answer, sources, steps, grounded },
            ],
          }));
        }
      }
      if (!finished) throw new Error("The connection closed before the answer was finished.");
    } catch (e) {
      // The server only saves finished answers, so give the question back to edit or resend.
      setDrafts((old) => ({ ...old, [key]: question }));
      if (!controller.signal.aborted) fail(e);
    } finally {
      controllers.current.delete(controller);
      clearPending();
      if (!controller.signal.aborted) refreshSessions();
    }
  }

  async function removeSession(id: string) {
    try {
      pending[id]?.controller.abort();
      await api.deleteSession(id);
      if (current === id) open(null);
      refreshSessions();
    } catch (e) {
      fail(e);
    }
  }

  const key = current ?? "new";
  return (
    <div className="workspace">
      <button className="icon menu-button" aria-label="Open menu" onClick={() => setMenuOpen(true)}>
        <Menu size={20} />
      </button>
      {menuOpen && <div className="backdrop" onClick={() => setMenuOpen(false)} />}
      <aside className={menuOpen ? "sidebar open" : "sidebar"}>
        <div className="brand">
          <h1>Ask My Notes</h1>
          <button className="icon menu-close" aria-label="Close menu" onClick={() => setMenuOpen(false)}>
            <X size={18} />
          </button>
        </div>
        <button className="new-chat" onClick={() => open(null)}>
          <Plus size={16} /> New chat
        </button>
        <nav aria-label="Chats">
          {sessions.map((s) => (
            <div key={s.session_id} className={s.session_id === current ? "row active" : "row"}>
              <button className="row-main" onClick={() => open(s.session_id)}>
                <MessageSquare size={15} /> <span>{s.title}</span>
              </button>
              <DeleteButton label={`chat ${s.title}`} onDelete={() => removeSession(s.session_id)} />
            </div>
          ))}
          {!sessions.length && <p className="muted small">Your chats will appear here.</p>}
        </nav>
        <Library docs={docs} scope={scope} setScope={setScope} refresh={refreshDocs} onError={fail} />
        <div className="account">
          <span>{user.username}</span>
          <button className="icon" aria-label="Log out" title="Log out" onClick={onLogout}>
            <LogOut size={16} />
          </button>
        </div>
      </aside>
      <Chat
        key={key}
        messages={current ? messages[current] : []}
        pending={pending[key]}
        draft={drafts[key] ?? ""}
        setDraft={(text) => setDrafts((old) => ({ ...old, [key]: text }))}
        send={send}
        error={error}
        notice={health && !health.llm_configured
          ? "The server has no GROQ_API_KEY, so it can't answer yet. See the README."
          : ""}
        hasDocs={docs.length > 0}
        scopeCount={scope.size}
        webAvailable={health?.web_search ?? false}
        allowWeb={allowWeb}
        setAllowWeb={setAllowWeb}
      />
    </div>
  );
}
