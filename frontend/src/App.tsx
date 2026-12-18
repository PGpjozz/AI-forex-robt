import { useCallback, useEffect, useState } from "react";
import { api, type PairInfo, type Session } from "./api";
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

  const loadSessions = useCallback(() => api.sessions().then(setSessions).catch(() => {}), []);

  useEffect(() => {
    api.health().then((h) => setStatus({ ok: true, demo: h.demo }))
      .catch(() => setStatus({ ok: false, msg: "Can't reach the backend on :8000. Start it with uvicorn (see README)." }));
    api.pairs().then(setPairs).catch(() => {});
    loadSessions();
  }, [loadSessions]);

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
