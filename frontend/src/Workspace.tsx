import { Compass, Menu, Moon, PanelLeftOpen, PanelRight, Sun, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError, api, ask, type Doc, type Health, type Message, type Session, type Step, type User,
} from "./api";
import { Chat } from "./Chat";
import { Guide } from "./Guide";
import { Library } from "./Library";
import { Memory } from "./Memory";
import { Panel, type Tab } from "./Panel";
import { Sidebar, type View } from "./Sidebar";
import { Study } from "./Study";
import { applyTheme, savedTheme } from "./theme";

const COLLAPSED_KEY = "ask-my-notes-sidebar-hidden";
const WIDE = 1100; // below this the panel covers the chat, so it starts closed

/** A question being answered. Kept per chat, so switching chats does not lose the answer. */
export type Pending = { question: string; steps: Step[]; text: string; controller: AbortController };

/** A yes that is remembered in this browser. */
function useFlag(key: string): [boolean, () => void] {
  const [on, setOn] = useState(localStorage.getItem(key) === "true");
  const mark = useCallback(() => {
    localStorage.setItem(key, "true");
    setOn(true);
  }, [key]);
  return [on, mark];
}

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
  const [deep, setDeep] = useState(false);
  const [view, setView] = useState<View>("chat");
  const [error, setError] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(localStorage.getItem(COLLAPSED_KEY) === "true");
  const [panelOpen, setPanelOpen] = useState(window.innerWidth >= WIDE);
  const [tab, setTab] = useState<Tab>("documents");
  const [theme, setTheme] = useState(savedTheme);
  const [sessionsLoaded, setSessionsLoaded] = useState(false);
  // Remembered per account, since several people may share a browser.
  const [guideSeen, markGuideSeen] = useFlag(`ask-my-notes-guide-seen-${user.id}`);
  const [sourceOpened, markSourceOpened] = useFlag(`ask-my-notes-source-opened-${user.id}`);
  const controllers = useRef(new Set<AbortController>());

  const fail = useCallback(
    (e: unknown) => {
      if (e instanceof ApiError && e.status === 401) onLogout();
      else setError((e as Error).message);
    },
    [onLogout],
  );

  const refreshSessions = useCallback(async () => {
    try {
      setSessions(await api.sessions());
      setSessionsLoaded(true);
    } catch (e) {
      fail(e);
    }
  }, [fail]);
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
    show("chat");
  }

  function show(next: View) {
    setView(next);
    setError("");
    setMenuOpen(false);
  }

  function openPanel(next: Tab) {
    if (next === "guide") markGuideSeen();
    setTab(next);
    setPanelOpen(true);
  }

  function tryQuestion(question: string) {
    setDrafts((old) => ({ ...old, [current ?? "new"]: question }));
    if (window.innerWidth < WIDE) setPanelOpen(false); // it covers the question box
    setView("chat");
    // The question box may only now be appearing.
    setTimeout(() => document.getElementById("question")?.focus());
  }

  function askNow(question: string, doc?: string) {
    if (pending[current ?? "new"] || !loaded) return tryQuestion(question);
    if (window.innerWidth < WIDE) setPanelOpen(false);
    setView("chat");
    // Asking about a document that is not ticked would find nothing, so search them all again.
    const within = doc && scope.size && !scope.has(doc) ? new Set<string>() : scope;
    setScope(within);
    send(question, within);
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

  async function send(question: string, within = scope) {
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
        question, session_id: key, doc_ids: within.size ? [...within] : null, allow_web: allowWeb, deep,
      };
      setDeep(false); // it uses many model calls, so it is chosen for one question at a time
      for await (const event of ask(query, controller.signal)) {
        if (event.type === "step") {
          const { node, title, detail } = event;
          update((p) => ({ steps: [...p.steps, { node, title, detail }] }));
        } else if (event.type === "token") update((p) => ({ text: p.text + event.text }));
        else if (event.type === "reset") update(() => ({ text: "" }));
        else if (event.type === "error") throw new Error(event.message);
        else {
          finished = true;
          const { answer, sources, steps, grounded, followups } = event;
          clearPending(); // in the same render as the saved answer, so nothing shows twice
          setMessages((old) => ({
            ...old,
            [key]: [
              ...(old[key] ?? []),
              { role: "user", content: question, sources: [], steps: [], grounded: null, followups: [] },
              { role: "assistant", content: answer, sources, steps, grounded, followups },
            ],
          }));
        }
      }
      if (!finished) throw new Error("The connection closed before the answer was finished.");
    } catch (e) {
      // The server only saves finished answers, so give the question back to edit or resend.
      setDrafts((old) => ({ ...old, [key]: question }));
      setDeep(deep);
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

  // One question from each document first, then their second ones.
  const starters = [0, 1, 2].flatMap((n) => docs.flatMap((d) => d.questions[n] ?? [])).slice(0, 3);
  const key = current ?? "new";
  const title = view !== "chat" ? { study: "Study", memory: "Memory" }[view] : sessions.find((s) => s.session_id === current)?.title ?? "New chat";
  return (
    <div className={collapsed ? "workspace collapsed" : "workspace"}>
      {menuOpen && <div className="backdrop" onClick={() => setMenuOpen(false)} />}
      <Sidebar
        user={user}
        sessions={sessions}
        current={current}
        view={view}
        onView={show}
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
          <div className="guide-button">
            <button
              className="icon"
              aria-label="How to use this app"
              title="How to use this app"
              onClick={() => (panelOpen && tab === "guide" ? setPanelOpen(false) : openPanel("guide"))}
            >
              <Compass size={19} />
            </button>
            {sessionsLoaded && !sessions.length && !guideSeen && (
              <div className="pointer" role="note">
                <p><strong>New here?</strong> Follow the compass to learn how to use the app.</p>
                <button className="link" onClick={() => openPanel("guide")}>Show me around</button>
                <button className="icon" aria-label="Dismiss" onClick={markGuideSeen}><X size={15} /></button>
              </div>
            )}
          </div>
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
            aria-label="Documents panel"
            title="Documents panel"
            aria-expanded={panelOpen}
            onClick={() => setPanelOpen(!panelOpen)}
          >
            <PanelRight size={18} />
          </button>
        </header>
        {view !== "chat" && error && <p className="alert page-alert" role="alert">{error}</p>}
        {view === "study" && <Study docs={docs} openDocuments={() => openPanel("documents")} />}
        {view === "memory" && <Memory onTry={tryQuestion} onError={fail} />}
        {view === "chat" && <Chat
          key={key}
          messages={current ? messages[current] : []}
          pending={pending[key]}
          draft={drafts[key] ?? ""}
          setDraft={(text) => setDrafts((old) => ({ ...old, [key]: text }))}
          send={askNow}
          error={error}
          notice={health && !health.llm_configured
            ? "The server has no GROQ_API_KEY, so it can't answer yet. See the README."
            : ""}
          hasDocs={docs.length > 0}
          starters={starters}
          scopeCount={scope.size}
          webAvailable={health?.web_search ?? false}
          allowWeb={allowWeb}
          setAllowWeb={setAllowWeb}
          deep={deep}
          setDeep={setDeep}
          openDocuments={() => openPanel("documents")}
          onSourceOpened={markSourceOpened}
        />}
      </div>
      {panelOpen && <div className="backdrop panel-backdrop" onClick={() => setPanelOpen(false)} />}
      <Panel
        open={panelOpen}
        tab={tab}
        setTab={openPanel}
        onClose={() => setPanelOpen(false)}
        docCount={docs.length}
        guide={
          <Guide
            done={{
              added: docs.length > 0,
              asked: sessions.some((s) => s.title !== "New Chat"), // renamed after the first answer
              opened: sourceOpened,
            }}
            firstDocument={docs[0]?.name}
            onAdd={() => openPanel("documents")}
            onTry={tryQuestion}
          />
        }
      >
        <Library docs={docs} scope={scope} setScope={setScope} refresh={refreshDocs} onAsk={askNow} onError={fail} />
      </Panel>
    </div>
  );
}
