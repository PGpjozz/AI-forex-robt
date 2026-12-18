import { useState } from "react";
import { api } from "../api";

export function Login({ configured, onDone }: { configured: boolean; onDone: () => void }) {
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await api.login(pw); onDone(); }
    catch (e2) { setErr((e2 as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="login">
      <form className="card" onSubmit={submit}>
        <h2>Forex Pattern Lab</h2>
        {configured ? (
          <>
            <p className="muted">Private app. Enter your password.</p>
            <input type="password" autoFocus autoComplete="current-password" value={pw}
                   onChange={(e) => setPw(e.target.value)} placeholder="Password" />
            {err && <p className="error">{err}</p>}
            <button className="primary wide" disabled={!pw || busy}>{busy ? "Checking…" : "Log in"}</button>
          </>
        ) : (
          <p className="note">This app is locked until a password is set. In Vercel: Project → Settings →
            Environment Variables → add <code>APP_PASSWORD</code>, then redeploy.</p>
        )}
      </form>
    </div>
  );
}
