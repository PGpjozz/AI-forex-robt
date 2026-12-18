import { useState } from "react";
import { api, type PairInfo, type Session, type Timeframe } from "../api";

const day = 86_400_000;
const toInput = (d: Date) => d.toISOString().slice(0, 10);

export function NewSessionForm({ pairs, onCreated }: { pairs: PairInfo[]; onCreated: (s: Session) => void }) {
  const [open, setOpen] = useState(false);
  const [pair, setPair] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [stepTf, setStepTf] = useState<Timeframe>("H1");
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const pick = (p: string) => {
    setPair(p);
    const info = pairs.find((x) => x.pair === p);
    if (info) {
      const first = new Date(info.first).getTime(), last = new Date(info.last).getTime();
      // keep ~60% of the data before the start as history for pattern search
      setStart(toInput(new Date(first + Math.max(30 * day, (last - first) * 0.6))));
      setEnd(toInput(new Date(last)));
    }
  };

  const submit = async () => {
    setErr(null);
    try {
      const s = await api.createSession({ pair, start: `${start}T00:00:00Z`, end: `${end}T00:00:00Z`,
                                          step_timeframe: stepTf, name });
      setOpen(false); onCreated(s);
    } catch (e) { setErr((e as Error).message); }
  };

  if (!open) return <button className="primary" onClick={() => { setOpen(true); if (!pair && pairs[0]) pick(pairs[0].pair); }}>+ New session</button>;
  const info = pairs.find((x) => x.pair === pair);
  return (
    <div className="popover">
      <h3>New replay session</h3>
      {pairs.length === 0 && <p className="error">No price data loaded yet. Run the ingest script first (see README).</p>}
      <label>Pair<select value={pair} onChange={(e) => pick(e.target.value)}>
        {pairs.map((p) => <option key={p.pair}>{p.pair}</option>)}
      </select></label>
      {info && <p className="muted small">Data: {info.first.slice(0, 10)} → {info.last.slice(0, 10)}</p>}
      <label>Start<input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
      <label>End<input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
      <label>Step size<select value={stepTf} onChange={(e) => setStepTf(e.target.value as Timeframe)}>
        {(["M15", "H1", "H4", "D1"] as Timeframe[]).map((t) => <option key={t}>{t}</option>)}
      </select></label>
      <label>Name (optional)<input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. March breakout practice" /></label>
      {err && <p className="error">{err}</p>}
      <div className="actions">
        <button onClick={() => setOpen(false)}>Cancel</button>
        <button className="primary" disabled={!pair || !start || !end} onClick={submit}>Create</button>
      </div>
    </div>
  );
}
