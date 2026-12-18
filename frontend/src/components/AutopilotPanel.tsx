import { useEffect, useRef, useState } from "react";
import { api, type AutopilotStatus, type Session, type Timeframe, fmtTime, pct } from "../api";

interface Props {
  session: Session;
  timeframe: Timeframe;
  onProgress: (s: Session) => void;       // clock moved: refresh the chart
  onRunningChange: (running: boolean) => void;
}

const verdict = (st: AutopilotStatus) => {
  const sc = st.score;
  if (!sc.resolved) return "No graded calls yet.";
  const skill = sc.brier_skill ?? 0;
  const base = skill > 0.02 ? "Beating a coin flip" : skill > -0.02 ? "No better than a coin flip" : "Worse than a coin flip";
  const sample = sc.resolved < 50 ? " Under 50 graded calls, so this is mostly noise." :
    skill > 0.02 && sc.resolved < 200 ? " Promising, but only if it holds over a longer run and other periods." :
    skill > 0.02 ? " Check it on other pairs and periods before trusting it." :
    " The pattern search found no usable edge here.";
  return `${base} (skill ${skill.toFixed(3)}, ${sc.resolved} graded calls).${sample}`;
};

export function AutopilotPanel({ session, timeframe, onProgress, onRunningChange }: Props) {
  const [open, setOpen] = useState(false);
  const [window_, setWindow] = useState(48);
  const [horizon, setHorizon] = useState(12);
  const [stepBars, setStepBars] = useState(6);
  const [minMatches, setMinMatches] = useState(20);
  const [minLean, setMinLean] = useState(5);
  const [regimeFilter, setRegimeFilter] = useState(false);
  const [requireEdge, setRequireEdge] = useState(false);
  const [useCal, setUseCal] = useState(true);
  const [st, setSt] = useState<AutopilotStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const lastClock = useRef<string | null>(null);
  const running = st?.status === "running";

  // resume display if a job is already running on this session
  useEffect(() => {
    setSt(null); lastClock.current = null;
    api.autopilotForSession(session.id).then((j) => { if (j) { setSt(j); setOpen(true); } }).catch(() => {});
  }, [session.id]);

  useEffect(() => onRunningChange(running), [running]); // eslint-disable-line react-hooks/exhaustive-deps

  // poll while running
  useEffect(() => {
    if (!running || !st) return;
    const t = setInterval(async () => {
      try {
        const j = await api.autopilotStatus(st.id);
        setSt(j);
        if (j.clock && j.clock !== lastClock.current) {
          lastClock.current = j.clock;
          onProgress(await api.session(session.id));
        }
      } catch (e) { setErr((e as Error).message); }
    }, 1500);
    return () => clearInterval(t);
  }, [running, st?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setErr(null);
    try {
      setSt(await api.autopilotStart(session.id, {
        timeframe, window: window_, horizon, step_bars: stepBars, min_matches: minMatches,
        min_lean: minLean / 100, regime_filter: regimeFilter, require_edge: requireEdge, use_calibration: useCal,
      }));
    } catch (e) { setErr((e as Error).message); }
  };
  const stop = async () => { if (st) setSt(await api.autopilotStop(st.id)); };

  const sc = st?.score;
  return (
    <div className={`card autopilot ${running ? "live" : ""}`}>
      <div className="card-head">
        <h3>🤖 Autopilot <span className="muted">— let the pattern search make the calls through history</span></h3>
        {!running && <button onClick={() => setOpen(!open)}>{open ? "Hide" : "Set up"}</button>}
      </div>
      {open && !running && (
        <>
          <p className="muted small">
            From the replay clock ({fmtTime(session.clock)}) to the session end, every {stepBars} × {session.step_timeframe} it searches
            for similar past {timeframe} charts and logs a call when they lean at least {minLean} points away from 50%.
            It never sees data after the clock. Tip: use a fresh session for each run so results don't mix with your own calls.
          </p>
          <div className="inline">
            <label>Window<input type="number" min={5} max={500} value={window_} onChange={(e) => setWindow(+e.target.value)} /></label>
            <label>Horizon<input type="number" min={1} max={500} value={horizon} onChange={(e) => setHorizon(+e.target.value)} /></label>
            <label>Every (bars)<input type="number" min={1} max={500} value={stepBars} onChange={(e) => setStepBars(+e.target.value)} /></label>
            <label>Min matches<input type="number" min={1} max={200} value={minMatches} onChange={(e) => setMinMatches(+e.target.value)} /></label>
            <label>Min lean (pts)<input type="number" min={0} max={45} value={minLean} onChange={(e) => setMinLean(+e.target.value)} /></label>
          </div>
          <div className="inline">
            <label className="check"><input type="checkbox" checked={regimeFilter} onChange={(e) => setRegimeFilter(e.target.checked)} />same regime only</label>
            <label className="check" title="Only call when the 95% range of the matches excludes the baseline">
              <input type="checkbox" checked={requireEdge} onChange={(e) => setRequireEdge(e.target.checked)} />only clear edges</label>
            <label className="check" title="Correct probabilities using earlier autopilot calls that were already graded (no lookahead)">
              <input type="checkbox" checked={useCal} onChange={(e) => setUseCal(e.target.checked)} />self-calibrate</label>
            <button className="primary" onClick={start}>Run autopilot</button>
          </div>
        </>
      )}
      {err && <p className="error">{err}</p>}
      {st && (
        <>
          <div className="progress"><div style={{ width: `${Math.round(st.progress * 100)}%` }} /></div>
          <p className="small">
            {st.status === "running" ? "Running" : st.status === "done" ? "Finished" : st.status === "stopped" ? "Stopped" : "Error"}
            {" · "}step {st.steps_done}/{st.steps_total} · clock {fmtTime(st.clock)} · {st.calls} calls
            {st.calibrated_calls > 0 && ` (${st.calibrated_calls} self-calibrated)`} · strategy <code>{st.params.strategy}</code>
            {running && <button className="link" onClick={stop}>stop</button>}
          </p>
          {st.error && <p className="error">{st.error}</p>}
          {sc && sc.resolved > 0 && (
            <div className="stats">
              <div><span>Graded</span><b>{sc.resolved}</b><small>{sc.open} open</small></div>
              <div><span>Hit rate</span><b>{pct(sc.hit_rate)}</b></div>
              <div><span>Brier skill</span><b className={(sc.brier_skill ?? 0) > 0.02 ? "up" : (sc.brier_skill ?? 0) < -0.02 ? "down" : ""}>{sc.brier_skill}</b><small>&gt;0 beats 50/50</small></div>
              <div><span>Total pips</span><b className={(sc.total_pips ?? 0) > 0 ? "up" : "down"}>{sc.total_pips}</b><small>avg {sc.avg_pips} · before costs</small></div>
            </div>
          )}
          {st.status !== "running" && sc && <p className="verdict small">{verdict(st)}</p>}
          {st.status !== "running" && sc && sc.resolved > 0 && (
            <p className="muted small">Details: Journal tab (By tag shows results per regime and session) · Calibration tab, filter by tag
              <code> {`strategy:${st.params.strategy}`}</code>. Pips are before spread and commission, so real results would be lower.</p>
          )}
        </>
      )}
    </div>
  );
}
