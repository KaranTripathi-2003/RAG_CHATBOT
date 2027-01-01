import { Brain, GraduationCap, LogOut, PanelLeftClose, Plus, X } from "lucide-react";
import type { Session, User } from "./api";
import { DeleteButton } from "./DeleteButton";
import { Logo } from "./Logo";

/** What fills the middle of the window. */
export type View = "chat" | "study" | "memory";

const PLACES = [
  { view: "study", icon: GraduationCap, name: "Study" },
  { view: "memory", icon: Brain, name: "Memory" },
] as const;

type Props = {
  user: User;
  sessions: Session[];
  current: string | null;
  view: View;
  onView: (view: View) => void;
  open: boolean;
  onSelect: (id: string | null) => void;
  onDelete: (id: string) => void;
  onClose: () => void;
  onCollapse: () => void;
  onLogout: () => void;
};

const DAY = 24 * 60 * 60 * 1000;

/** Group chats by age. The server sends UTC times without a zone, newest first. */
export function groupByAge(sessions: Session[], now = new Date()): [string, Session[]][] {
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const groups: Record<string, Session[]> = {};
  for (const s of sessions) {
    const time = new Date(`${s.created_at}Z`).getTime();
    const name = time >= today ? "Today" : time >= today - 7 * DAY ? "Last 7 days" : "Older";
    (groups[name] ??= []).push(s);
  }
  return Object.entries(groups);
}

export function Sidebar(props: Props) {
  const { user, sessions, view } = props;
  const current = view === "chat" ? props.current : null;
  return (
    <aside className={props.open ? "sidebar open" : "sidebar"}>
      <div className="sidebar-top">
        <div className="brand"><Logo /> Ask My Notes</div>
        <button className="icon only-narrow" aria-label="Close menu" onClick={props.onClose}>
          <X size={18} />
        </button>
        <button
          className="icon only-wide"
          aria-label="Hide sidebar"
          title="Hide sidebar"
          onClick={props.onCollapse}
        >
          <PanelLeftClose size={18} />
        </button>
      </div>
      <button className="new-chat" onClick={() => props.onSelect(null)}>
        <Plus size={17} /> New chat
      </button>
      <div className="places">
        {PLACES.map(({ view: place, icon: Icon, name }) => (
          <button key={place} aria-current={view === place ? "page" : undefined} onClick={() => props.onView(place)}>
            <Icon size={17} aria-hidden /> {name}
          </button>
        ))}
      </div>
      <nav aria-label="Chats">
        {groupByAge(sessions).map(([name, items]) => (
          <section key={name}>
            <h2>{name}</h2>
            {items.map((s) => (
              <div key={s.session_id} className={s.session_id === current ? "chat-row active" : "chat-row"}>
                <button
                  aria-current={s.session_id === current ? "page" : undefined}
                  title={s.title}
                  onClick={() => props.onSelect(s.session_id)}
                >
                  {s.title}
                </button>
                <DeleteButton label={`chat ${s.title}`} onDelete={() => props.onDelete(s.session_id)} />
              </div>
            ))}
          </section>
        ))}
        {!sessions.length && <p>Your chats will appear here.</p>}
      </nav>
      <div className="account">
        <span className="avatar" aria-hidden>{user.username[0].toUpperCase()}</span>
        <span className="account-name" title={user.email}>{user.username}</span>
        <button className="icon" aria-label="Log out" title="Log out" onClick={props.onLogout}>
          <LogOut size={17} />
        </button>
      </div>
    </aside>
  );
}
