import { useEffect, useRef, useState } from "react";
import { api, type AutopilotChunk, type Session, type Timeframe, fmtTime, pct } from "../api";

interface Props {
  session: Session;
  timeframe: Timeframe;
  onProgress: (s: Session) => void;       // clock moved: refresh the chart
  onRunningChange: (running: boolean) => void;
}

interface Run {
  status: "running" | "done" | "stopped" | "error";
  startClock: string; last: AutopilotChunk | null; chunks: number; error?: string;
}

const verdict = (c: AutopilotChunk) => {
  const sc = c.score;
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
  const [run, setRun] = useState<Run | null>(null);
  const stopRef = useRef(false);
  const running = run?.status === "running";

  useEffect(() => { setRun(null); }, [session.id]);
  useEffect(() => onRunningChange(running), [running]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    stopRef.current = false;
    const params = {
      timeframe, window: window_, horizon, step_bars: stepBars, min_matches: minMatches,
      min_lean: minLean / 100, regime_filter: regimeFilter, require_edge: requireEdge,
      use_calibration: useCal, budget_seconds: 15,
    };
    let state: Run = { status: "running", startClock: session.clock, last: null, chunks: 0 };
    setRun(state);
    // The server runs ~15 s per request (fits serverless limits); keep asking until finished.
    while (!stopRef.current) {
      try {
        const c = await api.autopilotRun(session.id, params);
        state = { ...state, last: c, chunks: state.chunks + 1 };
        setRun(state);
        onProgress(await api.session(session.id));
        if (c.finished) { setRun({ ...state, status: "done" }); return; }
      } catch (e) {
        setRun({ ...state, status: "error", error: (e as Error).message });
        return;
      }
    }
    setRun({ ...state, status: "stopped" });
  };

  const c = run?.last;
  const progress = run && c ? Math.min(1, (new Date(c.clock).getTime() - new Date(run.startClock).getTime()) /
    Math.max(1, new Date(c.end).getTime() - new Date(run.startClock).getTime())) : 0;
  const sc = c?.score;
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
      {run && (
        <>
          <div className="progress"><div style={{ width: `${Math.round(progress * 100)}%` }} /></div>
          <p className="small">
            {run.status === "running" ? "Running" : run.status === "done" ? "Finished" : run.status === "stopped" ? "Stopped" : "Error"}
            {c && <> · clock {fmtTime(c.clock)} · {c.totals.calls} calls
              {c.totals.calibrated_calls > 0 && ` (${c.totals.calibrated_calls} self-calibrated)`} · strategy <code>{c.strategy}</code></>}
            {running && <button className="link" onClick={() => { stopRef.current = true; }}>stop</button>}
          </p>
          {run.error && <p className="error">{run.error}</p>}
          {sc && sc.resolved > 0 && (
            <div className="stats">
              <div><span>Graded</span><b>{sc.resolved}</b><small>{sc.open} open</small></div>
              <div><span>Hit rate</span><b>{pct(sc.hit_rate)}</b></div>
              <div><span>Brier skill</span><b className={(sc.brier_skill ?? 0) > 0.02 ? "up" : (sc.brier_skill ?? 0) < -0.02 ? "down" : ""}>{sc.brier_skill}</b><small>&gt;0 beats 50/50</small></div>
              <div><span>Total pips</span><b className={(sc.total_pips ?? 0) > 0 ? "up" : "down"}>{sc.total_pips}</b><small>avg {sc.avg_pips} · before costs</small></div>
            </div>
          )}
          {run.status !== "running" && c && <p className="verdict small">{verdict(c)}</p>}
          {run.status !== "running" && sc && sc.resolved > 0 && c && (
            <p className="muted small">Details: Journal tab (By tag shows results per regime and session) · Calibration tab, filter by tag
              <code> {`strategy:${c.strategy}`}</code>. Pips are before spread and commission, so real results would be lower.</p>
          )}
        </>
      )}
    </div>
  );
}
