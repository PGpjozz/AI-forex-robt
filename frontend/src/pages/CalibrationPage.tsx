import { useEffect, useState } from "react";
import { api, type CalibrationReport, pct } from "../api";

function Reliability({ curve }: { curve: NonNullable<CalibrationReport["reliability_curve"]> }) {
  const W = 360, H = 360, P = 40;
  const x = (v: number) => P + v * (W - 2 * P);
  const y = (v: number) => H - P - v * (H - 2 * P);
  const maxN = Math.max(...curve.map((c) => c.count), 1);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="reliability">
      {[0, 0.25, 0.5, 0.75, 1].map((t) => (
        <g key={t}>
          <line x1={x(t)} y1={y(0)} x2={x(t)} y2={y(1)} className="gridline" />
          <line x1={x(0)} y1={y(t)} x2={x(1)} y2={y(t)} className="gridline" />
          <text x={x(t)} y={H - P + 16} textAnchor="middle">{t * 100}%</text>
          <text x={P - 6} y={y(t) + 4} textAnchor="end">{t * 100}%</text>
        </g>
      ))}
      <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} className="diag" />
      <polyline className="curve" points={curve.map((c) => `${x(c.avg_p_up)},${y(c.actual_up)}`).join(" ")} />
      {curve.map((c) => (
        <g key={c.bin}>
          <line x1={x(c.avg_p_up)} x2={x(c.avg_p_up)} y1={y(c.ci95[0])} y2={y(c.ci95[1])} className="ci" />
          <circle cx={x(c.avg_p_up)} cy={y(c.actual_up)} r={3 + 7 * Math.sqrt(c.count / maxN)} className="dot">
            <title>{`said ${pct(c.avg_p_up)}, happened ${pct(c.actual_up)} (${c.count} calls)`}</title>
          </circle>
        </g>
      ))}
      <text x={W / 2} y={H - 4} textAnchor="middle" className="axis">what you said (p up)</text>
      <text x={12} y={H / 2} textAnchor="middle" transform={`rotate(-90 12 ${H / 2})`} className="axis">how often it went up</text>
    </svg>
  );
}

function Rolling({ pts }: { pts: NonNullable<CalibrationReport["rolling_brier"]> }) {
  if (pts.length < 2) return <p className="muted small">Needs more graded calls for a trend line.</p>;
  const W = 520, H = 160, P = 30;
  const ys = pts.map((p) => p.brier);
  const lo = Math.min(...ys, 0.15), hi = Math.max(...ys, 0.3);
  const x = (i: number) => P + (i / (pts.length - 1)) * (W - 2 * P);
  const y = (v: number) => H - P - ((v - lo) / (hi - lo)) * (H - 2 * P);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="rolling">
      <line x1={P} x2={W - P} y1={y(0.25)} y2={y(0.25)} className="diag" />
      <text x={W - P} y={y(0.25) - 4} textAnchor="end">0.25 coin flip</text>
      <polyline className="curve" points={pts.map((p, i) => `${x(i)},${y(p.brier)}`).join(" ")} />
      <text x={P} y={H - 8}>{pts[0].time.slice(0, 10)}</text>
      <text x={W - P} y={H - 8} textAnchor="end">{pts[pts.length - 1].time.slice(0, 10)}</text>
    </svg>
  );
}

export function CalibrationPage() {
  const [tag, setTag] = useState("");
  const [pair, setPair] = useState("");
  const [rep, setRep] = useState<CalibrationReport | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const t = setTimeout(() => {
      api.calibration({ tag: tag || undefined, pair: pair || undefined }).then(setRep).catch((e) => setErr((e as Error).message));
    }, 250);
    return () => clearTimeout(t);
  }, [tag, pair]);

  return (
    <div className="page">
      <div className="toolbar">
        <input placeholder="filter by tag (e.g. regime:trend_up)" value={tag} onChange={(e) => setTag(e.target.value)} />
        <input placeholder="pair" value={pair} onChange={(e) => setPair(e.target.value.toUpperCase())} />
      </div>
      {err && <div className="error">{err}</div>}
      {rep && rep.count === 0 && <div className="empty"><h2>No graded predictions yet</h2><p>Log predictions in a replay and step past their horizon. Calibration appears here.</p></div>}
      {rep && rep.count > 0 && (
        <>
          <p className="verdict">{rep.verdict}</p>
          <div className="stats big">
            <div><span>Graded calls</span><b>{rep.count}</b></div>
            <div><span>Brier</span><b>{rep.brier}</b><small>skill {rep.brier_skill}</small></div>
            <div><span>Calibration error</span><b>{rep.ece}</b><small>ECE, 0 = perfect</small></div>
            <div><span>Avg confidence</span><b>{pct(rep.avg_confidence)}</b><small>hit rate {pct(rep.hit_rate)}</small></div>
            <div><span>Overconfidence</span><b className={(rep.overconfidence ?? 0) > 0.05 ? "down" : ""}>{rep.overconfidence !== undefined ? `${rep.overconfidence > 0 ? "+" : ""}${(rep.overconfidence * 100).toFixed(1)} pts` : "—"}</b></div>
          </div>
          <div className="two">
            <div className="card">
              <h3>Reliability <span className="muted">— dots on the diagonal = honest</span></h3>
              {rep.reliability_curve && <Reliability curve={rep.reliability_curve} />}
              <p className="muted small">Below the line: overconfident on "up" calls. Above: underconfident. Bars show 95% ranges; bigger dots = more calls.</p>
            </div>
            <div className="card">
              <h3>Automatic correction</h3>
              {rep.recalibration && (
                <>
                  <p>{rep.recalibration.note}</p>
                  <table className="table">
                    <thead><tr><th>You say</th><th>Track record says</th></tr></thead>
                    <tbody>
                      {Object.entries(rep.recalibration.examples).map(([k, v]) => (
                        <tr key={k}><td>{pct(+k)}</td><td>{pct(v)}</td></tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="muted small">slope a = {rep.recalibration.a}, shift b = {rep.recalibration.b}, from {rep.recalibration.fitted_on} calls</p>
                </>
              )}
              {rep.decomposition && (
                <>
                  <h3>Brier breakdown</h3>
                  <div className="kv">
                    <span>Reliability (lower = better)</span><b>{rep.decomposition.reliability}</b>
                    <span>Resolution (higher = better)</span><b>{rep.decomposition.resolution}</b>
                    <span>Uncertainty (market)</span><b>{rep.decomposition.uncertainty}</b>
                  </div>
                </>
              )}
            </div>
          </div>
          <div className="card">
            <h3>Rolling Brier <span className="muted">— lower is better; are you improving?</span></h3>
            <Rolling pts={rep.rolling_brier ?? []} />
          </div>
        </>
      )}
    </div>
  );
}
