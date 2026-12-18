import { useEffect, useState } from "react";
import { api, type Prediction, type Score, type Session, callLabel, fmtPrice, fmtTime, pct } from "../api";

export function JournalPage({ sessions, session }: { sessions: Session[]; session: Session | null }) {
  const [sid, setSid] = useState<string>(session?.id ?? "");
  const [score, setScore] = useState<Score | null>(null);
  const [preds, setPreds] = useState<Prediction[]>([]);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setErr(null);
    Promise.all([api.score(sid || undefined), sid ? api.predictions(sid) : Promise.resolve([] as Prediction[])])
      .then(([s, p]) => { setScore(s); setPreds(p); })
      .catch((e) => setErr((e as Error).message));
  }, [sid]);

  return (
    <div className="page">
      <div className="toolbar">
        <select value={sid} onChange={(e) => setSid(e.target.value)}>
          <option value="">All sessions</option>
          {sessions.map((s) => <option key={s.id} value={s.id}>{s.name || s.pair} · {s.pair}</option>)}
        </select>
      </div>
      {err && <div className="error">{err}</div>}
      {score && (
        <>
          <div className="stats big">
            <div><span>Graded</span><b>{score.resolved}</b><small>{score.open} open · {score.void} void</small></div>
            <div><span>Hit rate</span><b>{pct(score.hit_rate)}</b></div>
            <div><span>Brier</span><b>{score.brier ?? "—"}</b><small>0.25 = coin flip</small></div>
            <div><span>Skill</span><b className={(score.brier_skill ?? 0) > 0 ? "up" : "down"}>{score.brier_skill ?? "—"}</b><small>&gt;0 beats 50/50</small></div>
            <div><span>Total pips</span><b className={(score.total_pips ?? 0) > 0 ? "up" : "down"}>{score.total_pips ?? "—"}</b><small>avg {score.avg_pips ?? "—"}</small></div>
          </div>
          {score.note && <p className="muted">{score.note}</p>}
          {score.small_sample_warning && <p className="note">⚠ Fewer than 50 graded predictions: these numbers are mostly noise so far.</p>}
          {score.by_tag && Object.keys(score.by_tag).length > 0 && (
            <div className="card">
              <h3>By tag <span className="muted">— where do your calls work?</span></h3>
              <table className="table">
                <thead><tr><th>Tag</th><th>Calls</th><th>Hit rate</th><th>Pips</th></tr></thead>
                <tbody>
                  {Object.entries(score.by_tag).sort((a, b) => b[1].count - a[1].count).map(([t, s]) => (
                    <tr key={t}><td>{t}</td><td>{s.count}</td><td>{pct(s.hit_rate)}</td>
                      <td className={s.total_pips > 0 ? "up" : "down"}>{s.total_pips}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {sid && (
        <div className="card">
          <h3>Predictions</h3>
          <table className="table">
            <thead><tr><th>Made</th><th title="Direction and confidence in that direction">Call</th><th>Horizon</th><th>Entry</th><th>Status</th><th>Outcome</th><th>Pips</th><th>Why</th><th>Tags</th></tr></thead>
            <tbody>
              {[...preds].reverse().map((p) => (
                <tr key={p.id}>
                  <td>{fmtTime(p.made_at)}</td>
                  <td className={p.direction === "up" ? "up" : "down"} title={`p(up) = ${pct(p.p_up)}`}>{callLabel(p)}</td>
                  <td>{p.horizon_bars}×{p.timeframe}</td><td>{fmtPrice(p.pair, p.entry_price)}</td><td>{p.status}</td>
                  <td>{p.outcome ?? "—"}</td>
                  <td className={(p.return_pips ?? 0) > 0 ? "up" : (p.return_pips ?? 0) < 0 ? "down" : ""}>{p.return_pips ?? "—"}</td>
                  <td className="small">{p.rationale}</td>
                  <td className="small muted">{p.tags.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {preds.length === 0 && <p className="muted">No predictions in this session yet.</p>}
        </div>
      )}
    </div>
  );
}
