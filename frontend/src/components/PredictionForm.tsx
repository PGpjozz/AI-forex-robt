import { useEffect, useState } from "react";
import { api, type Session, type Timeframe, pct, pipSize, priceDigits } from "../api";

interface Props {
  session: Session; timeframe: Timeframe; lastClose?: number; suggested: number | null; marketClosed?: boolean; onCreated: () => void;
}

export function PredictionForm({ session, timeframe, lastClose, suggested, marketClosed, onCreated }: Props) {
  const [pUp, setPUp] = useState(0.6);
  const [horizon, setHorizon] = useState(12);
  const [useLevels, setUseLevels] = useState(false);
  const [targetPips, setTargetPips] = useState(30);
  const [stopPips, setStopPips] = useState(20);
  const [rationale, setRationale] = useState("");
  const [tags, setTags] = useState("");
  const [calibrated, setCalibrated] = useState<{ value: number; note: string; fitted: boolean } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    let alive = true;
    api.calibrated(session.id, pUp)
      .then((r) => alive && setCalibrated({ value: r.calibrated_p_up, note: r.map.note, fitted: r.map.fitted }))
      .catch(() => alive && setCalibrated(null));
    return () => { alive = false; };
  }, [pUp, session.id, session.clock]);

  const up = pUp >= 0.5;
  const near = Math.abs(pUp - 0.5) < 0.02;
  const pip = pipSize(session.pair);
  const digits = priceDigits(session.pair);
  const target = lastClose !== undefined ? +(lastClose + (up ? 1 : -1) * targetPips * pip).toFixed(digits) : null;
  const stop = lastClose !== undefined ? +(lastClose - (up ? 1 : -1) * stopPips * pip).toFixed(digits) : null;

  const submit = async () => {
    setMsg(null);
    try {
      await api.predict(session.id, {
        timeframe, horizon_bars: horizon, p_up: pUp, rationale,
        target: useLevels ? target : null, stop: useLevels ? stop : null,
        tags: tags.split(",").map((t) => t.trim()).filter(Boolean),
      });
      setMsg({ ok: true, text: "Logged. It will be graded automatically when its horizon passes." });
      setRationale("");
      onCreated();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };

  return (
    <div className="card">
      <h3>Log a prediction <span className="muted">({timeframe})</span></h3>
      <div className="pslider">
        <span className="down">▼ down</span>
        <input type="range" min={0.05} max={0.95} step={0.01} value={pUp} onChange={(e) => setPUp(+e.target.value)} />
        <span className="up">up ▲</span>
      </div>
      <div className="pvalue">
        <b className={up ? "up" : "down"}>{pct(pUp, near ? 1 : 0)} chance up</b>
        <span className="muted"> → {up ? "UP" : "DOWN"} call, {pct(Math.max(pUp, 1 - pUp), near ? 1 : 0)} confident</span>
      </div>
      <div className="buttons-row">
        {suggested !== null && <button onClick={() => setPUp(suggested)}>Use pattern ({pct(suggested)})</button>}
        {calibrated?.fitted && calibrated.value !== pUp && (
          <button onClick={() => setPUp(calibrated.value)} title={calibrated.note}>Use calibrated ({pct(calibrated.value)})</button>
        )}
      </div>
      {calibrated?.fitted && <p className="muted small">Your track record says {pct(pUp)} really means about {pct(calibrated.value)}.</p>}
      <label>Horizon (candles)<input type="number" min={1} max={1000} value={horizon} onChange={(e) => setHorizon(+e.target.value)} /></label>
      <label className="check"><input type="checkbox" checked={useLevels} onChange={(e) => setUseLevels(e.target.checked)} />Target &amp; stop</label>
      {useLevels && (
        <div className="inline">
          <label>Target pips<input type="number" min={1} value={targetPips} onChange={(e) => setTargetPips(+e.target.value)} /></label>
          <label>Stop pips<input type="number" min={1} value={stopPips} onChange={(e) => setStopPips(+e.target.value)} /></label>
          <span className="muted small">{target} / {stop}</span>
        </div>
      )}
      <label>Why?<textarea rows={2} value={rationale} onChange={(e) => setRationale(e.target.value)} placeholder="e.g. double bottom at support, H4 trend up" /></label>
      <label>Tags<input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="double_bottom, london_open" /></label>
      <p className="muted small">Regime, volatility and session tags are added automatically.</p>
      {marketClosed && <p className="note">⚠ Market is closed at this clock. A prediction now uses the last traded price, the same as any other call made before the market reopens.</p>}
      {near && <p className="note">⚠ This is essentially a coin flip. Is it worth logging?</p>}
      <button className="primary wide" onClick={submit} disabled={pUp === 0.5}>Log {up ? "UP" : "DOWN"} prediction</button>
      {msg && <p className={msg.ok ? "ok" : "error"}>{msg.text}</p>}
    </div>
  );
}
