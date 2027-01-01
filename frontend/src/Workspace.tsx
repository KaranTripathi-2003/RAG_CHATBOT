import { Menu, Moon, PanelLeftOpen, PanelRight, Sun } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError, api, ask, type Doc, type Health, type Message, type Session, type Source, type Step, type User,
} from "./api";
import { Chat } from "./Chat";
import { Library } from "./Library";
import { Panel, type Shown, type Tab } from "./Panel";
import { Sidebar } from "./Sidebar";
import { applyTheme, savedTheme } from "./theme";

const NO_SOURCES: Shown = { sources: [], active: null };
const COLLAPSED_KEY = "ask-my-notes-sidebar-hidden";
const WIDE = 1100; // below this the panel covers the chat, so it starts closed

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
  const [collapsed, setCollapsed] = useState(localStorage.getItem(COLLAPSED_KEY) === "true");
  const [panelOpen, setPanelOpen] = useState(window.innerWidth >= WIDE);
  const [tab, setTab] = useState<Tab>("documents");
  const [shown, setShown] = useState<Shown>(NO_SOURCES);
  const [theme, setTheme] = useState(savedTheme);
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
    setShown(NO_SOURCES); // they belong to an answer in the previous chat
    setTab("documents");
  }

  function openPanel(next: Tab) {
    setTab(next);
    setPanelOpen(true);
  }

  function showSources(sources: Source[], active: number) {
    setShown({ sources, active });
    openPanel("sources");
  }

  function collapse(hide: boolean) {
    localStorage.setItem(COLLAPSED_KEY, String(hide));
    setCollapsed(hide);
  }

  function switchTheme() {
    const next = theme === "dark" ? "light" : "dark";
    applyTheme(next);
    setTheme(next);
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
  const title = sessions.find((s) => s.session_id === current)?.title ?? "New chat";
  return (
    <div className={collapsed ? "workspace collapsed" : "workspace"}>
      {menuOpen && <div className="backdrop" onClick={() => setMenuOpen(false)} />}
      <Sidebar
        user={user}
        sessions={sessions}
        current={current}
        open={menuOpen}
        onSelect={open}
        onDelete={removeSession}
        onClose={() => setMenuOpen(false)}
        onCollapse={() => collapse(true)}
        onLogout={onLogout}
      />
      <div className="center">
        <header className="topbar">
          <button className="icon only-narrow" aria-label="Open menu" onClick={() => setMenuOpen(true)}>
            <Menu size={19} />
          </button>
          {collapsed && (
            <button
              className="icon only-wide"
              aria-label="Show sidebar"
              title="Show sidebar"
              onClick={() => collapse(false)}
            >
              <PanelLeftOpen size={18} />
            </button>
          )}
          <h1>{title}</h1>
          <button
            className="icon"
            aria-label={theme === "dark" ? "Use light mode" : "Use dark mode"}
            title={theme === "dark" ? "Light mode" : "Dark mode"}
            onClick={switchTheme}
          >
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          <button
            className="icon"
            aria-label="Documents and sources"
            title="Documents and sources"
            aria-expanded={panelOpen}
            onClick={() => setPanelOpen(!panelOpen)}
          >
            <PanelRight size={18} />
          </button>
        </header>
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
          openDocuments={() => openPanel("documents")}
          onShow={showSources}
        />
      </div>
      {panelOpen && <div className="backdrop panel-backdrop" onClick={() => setPanelOpen(false)} />}
      <Panel
        open={panelOpen}
        tab={tab}
        setTab={setTab}
        onClose={() => setPanelOpen(false)}
        docCount={docs.length}
        shown={shown}
      >
        <Library docs={docs} scope={scope} setScope={setScope} refresh={refreshDocs} onError={fail} />
      </Panel>
    </div>
  );
}
