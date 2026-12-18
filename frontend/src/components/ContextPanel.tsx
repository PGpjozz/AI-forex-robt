import type { Confluence, Regime, Timeframe } from "../api";

const biasClass = (b?: string) => (b?.includes("bull") ? "up" : b?.includes("bear") ? "down" : "muted");
const label = (s?: string | null) => (s ? s.replace(/_/g, " ") : "—");

export function ContextPanel({ regime, confluence, timeframe }: { regime: Regime | null; confluence: Confluence | null; timeframe: Timeframe }) {
  return (
    <div className="card">
      <h3>Market context <span className="muted">at replay clock</span></h3>
      {regime && (
        <div className="kv">
          <span>Regime ({timeframe})</span><b>{label(regime.trend)}</b>
          <span>Volatility</span><b>{label(regime.vol)}</b>
          {regime.session && (<><span>Session</span><b>{label(regime.session)}</b></>)}
          {regime.adx !== undefined && (<><span>ADX</span><b>{regime.adx}</b></>)}
        </div>
      )}
      {regime?.note && <p className="muted small">{regime.note}</p>}
      {confluence && confluence.score !== null && (
        <>
          <div className="confluence-head">
            <span>Confluence</span>
            <b className={biasClass(confluence.bias)}>{label(confluence.bias)}</b>
            <span className="muted">score {confluence.score?.toFixed(2)}</span>
          </div>
          <div className="tf-bars">
            {confluence.timeframes.map((v) => (
              <div key={v.timeframe} className="tf-bar" title={v.available ? `RSI ${v.rsi}` : "not enough data"}>
                <span>{v.timeframe}</span>
                <div className="meter">
                  {v.available && (
                    <div className={(v.score ?? 0) >= 0 ? "fill up" : "fill down"}
                         style={{ width: `${Math.abs(v.score ?? 0) * 50}%`,
                                  left: (v.score ?? 0) >= 0 ? "50%" : `${50 - Math.abs(v.score ?? 0) * 50}%` }} />
                  )}
                </div>
                <span className={biasClass(v.bias)}>{v.available ? label(v.bias) : "n/a"}</span>
              </div>
            ))}
          </div>
          {confluence.summary && <p className="small">{confluence.summary}</p>}
        </>
      )}
    </div>
  );
}
