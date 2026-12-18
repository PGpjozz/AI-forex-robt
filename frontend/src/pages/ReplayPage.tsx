import { useCallback, useEffect, useState } from "react";
import {
  api, type Candle, type Confluence, type PairInfo, type PatternResult, type Prediction,
  type Regime, type Session, type Timeframe, TF_SECONDS, TIMEFRAMES, callLabel, fmtTime, priceDigits,
} from "../api";
import { PriceChart } from "../components/PriceChart";
import { NewSessionForm } from "../components/NewSessionForm";
import { PatternPanel } from "../components/PatternPanel";
import { AutopilotPanel } from "../components/AutopilotPanel";
import { PredictionForm } from "../components/PredictionForm";
import { ContextPanel } from "../components/ContextPanel";

interface Props {
  pairs: PairInfo[];
  sessions: Session[];
  session: Session | null;
  onSession: (s: Session | null) => void;
  onSessionsChanged: () => void;
}

export function ReplayPage({ pairs, sessions, session, onSession, onSessionsChanged }: Props) {
  const [tf, setTf] = useState<Timeframe>("H1");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [predictions, setPredictions] = useState<Prediction[]>([]);
  const [regime, setRegime] = useState<Regime | null>(null);
  const [confluence, setConfluence] = useState<Confluence | null>(null);
  const [pattern, setPattern] = useState<PatternResult | null>(null);
  const [suggested, setSuggested] = useState<number | null>(null);
  const [resolved, setResolved] = useState<Prediction[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [jumpTo, setJumpTo] = useState("");
  const [autoRunning, setAutoRunning] = useState(false);

  const refresh = useCallback(async (s: Session, timeframe: Timeframe) => {
    setError(null);
    try {
      const [c, p, r, cf] = await Promise.all([
        api.candles(s.id, timeframe, 300), api.predictions(s.id),
        api.regime(s.id, timeframe).catch(() => null), api.confluence(s.id).catch(() => null),
      ]);
      setCandles(c); setPredictions(p); setRegime(r); setConfluence(cf);
    } catch (e) { setError((e as Error).message); }
  }, []);

  useEffect(() => {
    setPattern(null);
    if (session) refresh(session, tf);
    else { setCandles([]); setPredictions([]); }
  }, [session?.id, session?.clock, tf, refresh]); // eslint-disable-line react-hooks/exhaustive-deps

  const move = async (fn: () => Promise<{ session: Session; resolved: Prediction[] }>) => {
    if (!session || busy || autoRunning) return;
    setBusy(true);
    try {
      const r = await fn();
      if (r.resolved.length) setResolved((prev) => [...r.resolved, ...prev].slice(0, 6));
      onSession(r.session);
      onSessionsChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  // keyboard: → steps one bar
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement
          || e.target instanceof HTMLSelectElement) && session) move(() => api.step(session.id, 1));
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });

  const atEnd = session ? new Date(session.clock) >= new Date(session.end) : false;
  const open = predictions.filter((p) => p.status === "open");
  const lastClose = candles[candles.length - 1]?.close;
  // Market closed (weekend/holiday): the latest candle is much older than the clock.
  const lastCandle = candles[candles.length - 1];
  const staleHours = session && lastCandle
    ? (new Date(session.clock).getTime() / 1000 - (lastCandle.time + TF_SECONDS[tf])) / 3600 : 0;
  const marketClosed = staleHours > Math.max(3, (2 * TF_SECONDS[tf]) / 3600);

  return (
    <div className="replay">
      <div className="toolbar">
        <select value={session?.id ?? ""} onChange={(e) => onSession(sessions.find((s) => s.id === e.target.value) ?? null)}>
          <option value="">— choose a replay session —</option>
          {sessions.map((s) => (
            <option key={s.id} value={s.id}>{s.name || s.pair} · {s.pair} · {fmtTime(s.clock)}</option>
          ))}
        </select>
        <NewSessionForm pairs={pairs} onCreated={(s) => { onSessionsChanged(); onSession(s); }} />
        {session && (
          <>
            <div className="seg">
              {TIMEFRAMES.filter((t) => t !== "M1").map((t) => (
                <button key={t} className={t === tf ? "on" : ""} onClick={() => setTf(t)}>{t}</button>
              ))}
            </div>
            <div className="seg">
              {[1, 6, 24].map((n) => (
                <button key={n} disabled={busy || atEnd || autoRunning} onClick={() => move(() => api.step(session.id, n))}
                        title={`Advance ${n} × ${session.step_timeframe}`}>+{n} {session.step_timeframe}</button>
              ))}
            </div>
            <input type="datetime-local" value={jumpTo} onChange={(e) => setJumpTo(e.target.value)} />
            <button disabled={!jumpTo || busy || autoRunning} onClick={() => move(() => api.jump(session.id, new Date(jumpTo + "Z").toISOString()))}>
              Jump
            </button>
          </>
        )}
      </div>

      {error && <div className="error" onClick={() => setError(null)}>{error}</div>}

      {!session ? (
        <div className="empty">
          <h2>Replay the market without seeing the future</h2>
          <p>Create a session above: pick a pair and a stretch of history. You'll step through it candle by candle,
            log predictions, and get graded automatically. Everything you see is limited to what was knowable at the replay clock.</p>
          <p className="muted">Tip: press → to step one candle.</p>
        </div>
      ) : (
        <div className="grid">
          <section className="main">
            <div className="clockbar">
              <span className="pair">{session.pair}</span>
              <span>Replay clock <b>{fmtTime(session.clock)}</b></span>
              {lastClose && <span>Last close <b>{lastClose.toFixed(priceDigits(session.pair))}</b></span>}
              <span className="muted">ends {fmtTime(session.end)}</span>
              {atEnd && <span className="tag warn">session finished</span>}
              {marketClosed && <span className="tag warn" title="Predictions made now all use the same stale price">
                market closed: last candle {Math.round(staleHours)}h old</span>}
            </div>
            <PriceChart pair={session.pair} timeframe={tf} candles={candles} predictions={predictions}
                        pattern={pattern} showMatches={12} />
            {resolved.length > 0 && (
              <div className="resolved">
                {resolved.map((p) => (
                  <div key={p.id} className={`toast ${p.status === "void" ? "" : (p.return_pips ?? 0) > 0 ? "good" : "bad"}`}>
                    {p.status === "void" ? "Voided" : `${callLabel(p)} → ${p.outcome}`}
                    {p.status !== "void" && <b> {(p.return_pips ?? 0) > 0 ? "+" : ""}{p.return_pips} pips</b>}
                  </div>
                ))}
                <button className="link" onClick={() => setResolved([])}>clear</button>
              </div>
            )}
            <AutopilotPanel session={session} timeframe={tf}
                            onProgress={(s) => { onSession(s); onSessionsChanged(); }}
                            onRunningChange={setAutoRunning} />
            <PatternPanel session={session} timeframe={tf} result={pattern}
                          onResult={(r) => { setPattern(r); setSuggested(r?.suggested_p_up ?? null); }} />
          </section>
          <aside className="side">
            <ContextPanel regime={regime} confluence={confluence} timeframe={tf} />
            {autoRunning ? <div className="card"><h3>Log a prediction</h3><p className="muted">Paused while the autopilot runs.</p></div> :
            <PredictionForm session={session} timeframe={tf} lastClose={lastClose} suggested={suggested} marketClosed={marketClosed}
                            onCreated={() => refresh(session, tf)} />}
            <div className="card">
              <h3>Open predictions <span className="muted">({open.length})</span></h3>
              {open.length === 0 && <p className="muted">None open.</p>}
              {open.map((p) => (
                <div key={p.id} className="row">
                  <span className={p.direction === "up" ? "up" : "down"}>{callLabel(p)}</span>
                  <span>{p.horizon_bars}×{p.timeframe}</span>
                  <span className="muted">{fmtTime(p.made_at)}</span>
                </div>
              ))}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
