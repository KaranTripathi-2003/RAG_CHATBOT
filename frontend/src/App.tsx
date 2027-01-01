import { useCallback, useEffect, useState } from "react";
import { ApiError, api, getToken, setToken, type User } from "./api";
import { Auth } from "./Auth";
import { Workspace } from "./Workspace";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(Boolean(getToken()));
  const [error, setError] = useState("");

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
  }, []);

  const loadUser = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setUser(await api.me());
    } catch (e) {
      // Only an invalid token signs the user out. A server that is down does not.
      if (e instanceof ApiError && e.status === 401) logout();
      else setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [logout]);

  useEffect(() => {
    if (getToken()) loadUser();
  }, [loadUser]);

  if (loading) return <div className="splash">Loading…</div>;
  if (error) {
    return (
      <div className="splash">
        <p>{error}</p>
        <button className="button primary" onClick={loadUser}>Try again</button>
      </div>
    );
  }
  if (!user) return <Auth onSignedIn={loadUser} />;
  return <Workspace user={user} onLogout={logout} />;
}
