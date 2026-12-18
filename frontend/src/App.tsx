import { useCallback, useEffect, useState } from "react";
import { api, type AuthStatus, type PairInfo, type Session } from "./api";
import { Login } from "./components/Login";
import { ReplayPage } from "./pages/ReplayPage";
import { JournalPage } from "./pages/JournalPage";
import { CalibrationPage } from "./pages/CalibrationPage";
import { CorrelationPage } from "./pages/CorrelationPage";

type Tab = "replay" | "journal" | "calibration" | "correlation";
const TABS: { id: Tab; label: string }[] = [
  { id: "replay", label: "Replay" }, { id: "journal", label: "Journal" },
  { id: "calibration", label: "Calibration" }, { id: "correlation", label: "Correlation" },
];

export function App() {
  const [tab, setTab] = useState<Tab>("replay");
  const [pairs, setPairs] = useState<PairInfo[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [session, setSession] = useState<Session | null>(null);
  const [status, setStatus] = useState<{ ok: boolean; demo?: boolean; msg?: string }>({ ok: true });

  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const loadSessions = useCallback(() => api.sessions().then(setSessions).catch(() => {}), []);

  const load = useCallback(() => {
    api.authStatus().then((a) => {
      setAuth(a);
      if (!a.authenticated) return;
      api.health().then((h) => setStatus(h.database_ready === false
        ? { ok: false, msg: "Database not connected yet: add a Neon database to the Vercel project, then redeploy." }
        : { ok: true, demo: h.demo }))
        .catch(() => setStatus({ ok: false, msg: "Can't reach the backend. Locally: start it with run-app.bat (see README)." }));
      api.pairs().then(setPairs).catch(() => {});
      loadSessions();
    }).catch(() => setStatus({ ok: false, msg: "Can't reach the backend. Locally: start it with run-app.bat (see README)." }));
  }, [loadSessions]);

  useEffect(() => {
    load();
    const onAuth = () => setAuth((a) => (a ? { ...a, authenticated: false } : a));
    window.addEventListener("fpl:auth", onAuth);
    return () => window.removeEventListener("fpl:auth", onAuth);
  }, [load]);

  if (auth && auth.auth_required && !auth.authenticated) {
    return <Login configured={auth.configured} onDone={load} />;
  }

  return (
    <div className="app">
      <header>
        <div className="brand">Forex Pattern Lab</div>
        <nav>
          {TABS.map((t) => (
            <button key={t.id} className={tab === t.id ? "on" : ""} onClick={() => setTab(t.id)}>{t.label}</button>
          ))}
        </nav>
        <div className="status">
          {status.demo && <span className="tag warn" title="Synthetic random data with no real edge">DEMO DATA</span>}
          <span className="muted small">Decision support only. Not financial advice.</span>
          {auth?.auth_required && <button className="link" onClick={() => api.logout().then(load)}>Log out</button>}
        </div>
      </header>
      {!status.ok && <div className="error banner">{status.msg}</div>}
      <main>
        {tab === "replay" && (
          <ReplayPage pairs={pairs} sessions={sessions} session={session} onSession={setSession} onSessionsChanged={loadSessions} />
        )}
        {tab === "journal" && <JournalPage sessions={sessions} session={session} />}
        {tab === "calibration" && <CalibrationPage />}
        {tab === "correlation" && <CorrelationPage pairs={pairs} />}
      </main>
    </div>
  );
}
