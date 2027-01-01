import { useState, type SubmitEvent } from "react";
import { api, setToken } from "./api";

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
    <main className="auth">
      <form className="auth-card" onSubmit={submit}>
        <h1>Ask My Notes</h1>
        <p className="muted">Answers from your own documents, with sources you can check.</p>
        <label>
          Username
          <input name="username" autoComplete="username" required minLength={signup ? 3 : 1} autoFocus />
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
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{signup ? "Create account" : "Log in"}</button>
        <button
          type="button"
          className="link"
          onClick={() => {
            setMode(signup ? "login" : "signup");
            setError("");
          }}
        >
          {signup ? "I already have an account" : "Create an account"}
        </button>
      </form>
    </main>
  );
}
