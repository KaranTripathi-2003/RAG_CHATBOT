import { useState, type SubmitEvent } from "react";
import { api, setToken } from "./api";
import { Logo } from "./Logo";

export function Auth({ onSignedIn }: { onSignedIn: () => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";

  async function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: string) => String(form.get(name) ?? "");
    setBusy(true);
    setError("");
    try {
      const { access_token } = signup
        ? await api.signup(value("username"), value("email"), value("password"))
        : await api.login(value("username"), value("password"));
      setToken(access_token);
      onSignedIn();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="auth">
      <section className="auth-intro">
        <div className="brand"><Logo size={32} /> Ask My Notes</div>
        <div className="auth-pitch">
          <h1>Ask your documents. Check the answer.</h1>
          <p>Every answer links to the passage it came from.</p>
          {/* A small picture of what an answer looks like */}
          <figure aria-hidden>
            <p>Sweden joined the war in 1630 under Gustavus Adolphus<span className="cite">1</span></p>
            <blockquote>
              <strong>history.pdf, page 12</strong>
              Sweden entered the war in 1630 under King Gustavus Adolphus, who was killed at Lützen.
            </blockquote>
          </figure>
        </div>
      </section>
      <main className="auth-main">
        <form className="auth-form" onSubmit={submit}>
          <h2>{signup ? "Create your account" : "Log in"}</h2>
          <label>
            Username
            <input
              name="username" autoComplete="username" required minLength={signup ? 3 : 1} autoFocus
            />
          </label>
          {signup && (
            <label>
              Email
              <input name="email" type="email" autoComplete="email" required />
            </label>
          )}
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete={signup ? "new-password" : "current-password"}
              required
              minLength={signup ? 8 : 1}
            />
            {signup && <small>At least 8 characters</small>}
          </label>
          {error && <p className="alert" role="alert">{error}</p>}
          <button className="button primary" disabled={busy}>
            {signup ? "Create account" : "Log in"}
          </button>
          <p className="switch">
            {signup ? "Already have an account?" : "New here?"}{" "}
            <button
              type="button"
              className="link"
              onClick={() => {
                setMode(signup ? "login" : "signup");
                setError("");
              }}
            >
              {signup ? "Log in instead" : "Create an account"}
            </button>
          </p>
        </form>
      </main>
    </div>
  );
}
