import { useState } from "react";
import { api, type PatternResult, type Session, type Timeframe, fmtTime, pct } from "../api";

interface Props {
  session: Session; timeframe: Timeframe; result: PatternResult | null;
  onResult: (r: PatternResult | null) => void;
}

export function PatternPanel({ session, timeframe, result, onResult }: Props) {
  const [win, setWin] = useState(48);
  const [horizon, setHorizon] = useState(12);
  const [k, setK] = useState(30);
  const [regimeFilter, setRegimeFilter] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = async () => {
    setBusy(true); setErr(null);
    try { onResult(await api.patterns(session.id, { timeframe, window: win, horizon, k, regime_filter: regimeFilter })); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };

  const d = result?.distribution;
  const edge = d?.edge_vs_baseline;
  return (
    <div className="card">
      <div className="card-head">
        <h3>Pattern search <span className="muted">— when the chart looked like this before…</span></h3>
        <div className="inline">
          <label>Window<input type="number" min={5} max={500} value={win} onChange={(e) => setWin(+e.target.value)} /></label>
          <label>Horizon<input type="number" min={1} max={500} value={horizon} onChange={(e) => setHorizon(+e.target.value)} /></label>
          <label>Matches<input type="number" min={1} max={200} value={k} onChange={(e) => setK(+e.target.value)} /></label>
          <label className="check"><input type="checkbox" checked={regimeFilter} onChange={(e) => setRegimeFilter(e.target.checked)} />same regime only</label>
          <button className="primary" disabled={busy} onClick={run}>{busy ? "Searching…" : `Find similar (${timeframe})`}</button>
          {result && <button onClick={() => onResult(null)}>Clear</button>}
        </div>
      </div>
      {err && <p className="error">{err}</p>}
      {result && (
        <>
          {result.timeframe !== timeframe && <p className="muted small">Results are for {result.timeframe}; switch the chart to {result.timeframe} to see the overlay.</p>}
          <div className="stats">
            <div><span>Went up</span><b>{pct(d?.p_up)}</b><small>95%: {pct(d?.p_up_ci95?.[0])}–{pct(d?.p_up_ci95?.[1])}</small></div>
            <div><span>Baseline</span><b>{pct(result.baseline.p_up)}</b><small>any window</small></div>
            <div><span>Edge</span><b className={edge === undefined ? "" : edge > 0 ? "up" : "down"}>{edge !== undefined ? `${edge > 0 ? "+" : ""}${(edge * 100).toFixed(0)} pts` : "—"}</b><small>vs baseline</small></div>
            <div><span>Median move</span><b>{d?.median_pips ?? "—"} p</b><small>after {result.horizon} bars</small></div>
            <div><span>Avg best / worst</span><b>+{d?.avg_mfe_pips ?? "—"} / −{d?.avg_mae_pips ?? "—"}</b><small>pips within horizon</small></div>
            <div className="highlight"><span>Suggested p(up)</span><b>{pct(result.suggested_p_up)}</b><small>shrunk to baseline</small></div>
          </div>
          {result.notes.map((n) => <p key={n} className="note">⚠ {n}</p>)}
          <p className="muted small">
            {result.matches.length} matches from {result.candidates_searched.toLocaleString()} windows
            {result.regime.filtered ? ` in the same regime (${result.regime.trend}, ${result.regime.vol} vol)` : ""}.
            Chart: thin blue = each match's path after it, yellow = median and middle 50%.
          </p>
          <details>
            <summary>Show matches</summary>
            <table className="table">
              <thead><tr><th>Ended</th><th>Distance</th><th>After {result.horizon}</th><th>Best</th><th>Worst</th><th>Regime</th></tr></thead>
              <tbody>
                {result.matches.map((m) => (
                  <tr key={m.end_time}>
                    <td>{fmtTime(m.end_time)}</td><td>{m.distance.toFixed(2)}</td>
                    <td className={m.forward_pips[m.forward_pips.length - 1] > 0 ? "up" : "down"}>{m.forward_pips[m.forward_pips.length - 1]} p</td>
                    <td>+{m.mfe_pips}</td><td>−{m.mae_pips}</td>
                    <td className="muted">{m.regime_trend ?? "—"} / {m.regime_vol ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </>
      )}
    </div>
  );
}
