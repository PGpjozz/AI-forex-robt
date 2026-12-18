import { useEffect, useState } from "react";
import { api, type CorrelationReport, type ExposureResult, type PairInfo, type Timeframe } from "../api";

const cellColor = (v: number) => {
  const a = Math.min(1, Math.abs(v));
  return v >= 0 ? `rgba(38,166,154,${a * 0.85})` : `rgba(239,83,80,${a * 0.85})`;
};

interface Pos { pair: string; direction: "up" | "down"; size: number }

export function CorrelationPage({ pairs }: { pairs: PairInfo[] }) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [tf, setTf] = useState<Timeframe>("H1");
  const [rep, setRep] = useState<CorrelationReport | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [positions, setPositions] = useState<Pos[]>([]);
  const [expo, setExpo] = useState<ExposureResult | null>(null);

  useEffect(() => {
    if (!chosen.length && pairs.length) {
      setChosen(pairs.slice(0, 4).map((p) => p.pair));
      setPositions(pairs.slice(0, 2).map((p, i) => ({ pair: p.pair, direction: i ? "down" : "up", size: 1 })));
    }
  }, [pairs]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (chosen.length < 2) { setRep(null); return; }
    setErr(null);
    api.correlation({ pairs: chosen, timeframe: tf }).then(setRep).catch((e) => setErr((e as Error).message));
  }, [chosen, tf]);

  const toggle = (p: string) => setChosen((c) => (c.includes(p) ? c.filter((x) => x !== p) : [...c, p]));
  const checkExposure = () =>
    api.exposure({ positions, timeframe: tf }).then(setExpo).catch((e) => setErr((e as Error).message));

  return (
    <div className="page">
      <div className="toolbar">
        {pairs.map((p) => (
          <label key={p.pair} className="check"><input type="checkbox" checked={chosen.includes(p.pair)} onChange={() => toggle(p.pair)} />{p.pair}</label>
        ))}
        <select value={tf} onChange={(e) => setTf(e.target.value as Timeframe)}>
          {(["M15", "H1", "H4", "D1"] as Timeframe[]).map((t) => <option key={t}>{t}</option>)}
        </select>
        <span className="muted small">Uses the latest data (live mode, not a replay clock).</span>
      </div>
      {err && <div className="error">{err}</div>}
      {chosen.length < 2 && <p className="muted">Pick at least two pairs.</p>}
      {rep && !rep.matrix && rep.notes.map((n) => <p key={n} className="note">⚠ {n}</p>)}
      {rep?.matrix && (
        <div className="two">
          <div className="card">
            <h3>Correlation <span className="muted">— last {rep.aligned_bars} candles · recent 50 in brackets</span></h3>
            <table className="heat">
              <thead><tr><th />{rep.pairs.map((p) => <th key={p}>{p}</th>)}</tr></thead>
              <tbody>
                {rep.pairs.map((a) => (
                  <tr key={a}><th>{a}</th>
                    {rep.pairs.map((b) => {
                      const v = rep.matrix![a][b], r = rep.matrix_recent![a][b];
                      return <td key={b} style={{ background: cellColor(v) }}>{v.toFixed(2)}{a !== b && <small> ({r.toFixed(2)})</small>}</td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            {rep.notes.map((n) => <p key={n} className="note">⚠ {n}</p>)}
            {rep.pairs_detail?.filter((d) => d.lead_lag).map((d) => (
              <p key={d.a + d.b} className="small">↪ {d.lead_lag!.leader} tends to lead {d.lead_lag!.follower} by {d.lead_lag!.bars} candle(s) (corr {d.lead_lag!.corr_at_lag}).</p>
            ))}
          </div>
          <div className="card">
            <h3>Exposure check <span className="muted">— before approving trades</span></h3>
            {positions.map((p, i) => (
              <div key={i} className="inline">
                <select value={p.pair} onChange={(e) => setPositions(positions.map((x, j) => j === i ? { ...x, pair: e.target.value } : x))}>
                  {pairs.map((q) => <option key={q.pair}>{q.pair}</option>)}
                </select>
                <select value={p.direction} onChange={(e) => setPositions(positions.map((x, j) => j === i ? { ...x, direction: e.target.value as "up" | "down" } : x))}>
                  <option value="up">buy (up)</option><option value="down">sell (down)</option>
                </select>
                <input type="number" min={0.01} step={0.5} value={p.size} onChange={(e) => setPositions(positions.map((x, j) => j === i ? { ...x, size: +e.target.value } : x))} />
                <button onClick={() => setPositions(positions.filter((_, j) => j !== i))}>✕</button>
              </div>
            ))}
            <div className="buttons-row">
              <button onClick={() => setPositions([...positions, { pair: pairs[0]?.pair ?? "EURUSD", direction: "up", size: 1 }])}>+ position</button>
              <button className="primary" disabled={!positions.length} onClick={checkExposure}>Check exposure</button>
            </div>
            {expo && (
              <>
                <div className="ccy">
                  {Object.entries(expo.by_currency).map(([c, v]) => (
                    <div key={c} className={v > 0 ? "up" : v < 0 ? "down" : "muted"}><b>{c}</b> {v > 0 ? "+" : ""}{v}</div>
                  ))}
                </div>
                {expo.warnings.length === 0 ? <p className="ok">No concentrated exposure found.</p>
                  : expo.warnings.map((w) => <p key={w} className="note">⚠ {w}</p>)}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
