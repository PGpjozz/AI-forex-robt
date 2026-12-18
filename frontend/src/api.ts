// Typed client for the FastAPI backend. All calls go through /api (proxied to :8000).

export type Timeframe = "M1" | "M5" | "M15" | "M30" | "H1" | "H4" | "D1";
export const TIMEFRAMES: Timeframe[] = ["M1", "M5", "M15", "M30", "H1", "H4", "D1"];
export const TF_SECONDS: Record<Timeframe, number> = {
  M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400,
};

export interface Candle { time: number; open: number; high: number; low: number; close: number; volume: number }
export interface PairInfo { pair: string; first: string; last: string; timeframes: string[] }

export interface Session {
  id: string; pair: string; start: string; end: string; clock: string;
  step_timeframe: Timeframe; name: string;
}

export interface Prediction {
  id: string; session_id: string; pair: string; timeframe: Timeframe;
  made_at: string; entry_time: string; entry_price: number; horizon_bars: number;
  p_up: number; target: number | null; stop: number | null; rationale: string; tags: string[];
  status: "open" | "resolved" | "void"; outcome: "target" | "stop" | "horizon" | null;
  exit_price: number | null; exit_time: string | null; resolve_at: string | null;
  went_up: boolean | null; return_pips: number | null; direction: "up" | "down"; confidence: number;
}

export interface CalibrationBucket { bucket: string; count: number; avg_confidence: number; hit_rate: number }
export interface TagStats { count: number; hit_rate: number; total_pips: number }
export interface Score {
  total: number; open: number; void: number; resolved: number; note?: string;
  hit_rate?: number; brier?: number; brier_skill?: number; log_loss?: number;
  total_pips?: number; avg_pips?: number; outcomes?: Record<string, number>;
  calibration?: CalibrationBucket[]; by_tag?: Record<string, TagStats>; small_sample_warning?: boolean;
}

export interface Match {
  start_time: string; end_time: string; distance: number; forward_pips: number[];
  mfe_pips: number; mae_pips: number; path_pips: number[];
  regime_trend: string | null; regime_vol: string | null;
}
export interface PatternResult {
  pair: string; timeframe: Timeframe; as_of: string; window: number; horizon: number;
  candidates_searched: number; query_path_pips: number[]; matches: Match[];
  distribution: {
    count?: number; p_up?: number; p_up_ci95?: [number, number]; p_up_weighted?: number;
    edge_vs_baseline?: number; mean_pips?: number; median_pips?: number;
    quantiles_pips?: Record<string, number>; avg_mfe_pips?: number; avg_mae_pips?: number;
  };
  baseline: { count?: number; p_up?: number; mean_pips?: number; median_pips?: number };
  per_horizon: { h: number; p_up: number; median_pips: number; p25_pips: number; p75_pips: number }[];
  suggested_p_up: number | null;
  regime: { trend?: string | null; vol?: string | null; filtered?: boolean };
  notes: string[];
}

export interface Regime {
  trend: string | null; vol: string | null; session: string | null;
  adx?: number; ema_slope_atr?: number; vol_rank?: number | null; note?: string;
}
export interface TfView {
  timeframe: Timeframe; available: boolean; score?: number; bias?: string; rsi?: number;
  votes?: { trend: number; momentum: number; position: number };
  regime?: { trend: string | null; vol: string | null } | null;
  pattern?: { suggested_p_up: number | null; matches: number; edge_vs_baseline?: number; notes: string[] };
}
export interface Confluence {
  score: number | null; bias: string; agreement?: number; summary?: string;
  timeframes: TfView[]; pattern_p_up?: number; note?: string;
}

export interface CorrelationReport {
  pairs: string[]; aligned_bars: number; notes: string[];
  matrix?: Record<string, Record<string, number>>;
  matrix_recent?: Record<string, Record<string, number>>;
  pairs_detail?: {
    a: string; b: string; corr: number; corr_recent: number; breakdown: boolean;
    lead_lag?: { leader: string; follower: string; bars: number; corr_at_lag: number };
  }[];
}
export interface ExposureResult {
  by_currency: Record<string, number>; warnings: string[];
  correlation?: Record<string, Record<string, number>>;
}

export interface CalibrationReport {
  count: number; note?: string; brier?: number; brier_skill?: number; ece?: number;
  decomposition?: { reliability: number; resolution: number; uncertainty: number };
  avg_confidence?: number; hit_rate?: number; overconfidence?: number; verdict?: string;
  reliability_curve?: { bin: string; count: number; avg_p_up: number; actual_up: number; ci95: [number, number] }[];
  rolling_brier?: { time: string; brier: number }[];
  recalibration?: { a: number; b: number; fitted: boolean; fitted_on: number; note: string;
                    examples: Record<string, number> };
}

export interface AutopilotSettings {
  timeframe: Timeframe; window: number; horizon: number; k: number; step_bars: number;
  min_matches: number; min_lean: number; regime_filter: boolean; require_edge: boolean;
  use_calibration: boolean; max_steps: number;
}
export interface AutopilotChunk {
  steps: number; calls: number; calibrated_calls: number; skipped_closed: number; skipped_no_lean: number;
  clock: string; end: string; finished: boolean; strategy: string;
  totals: { calls: number; calibrated_calls: number };
  score: Score;
}
export interface AuthStatus { auth_required: boolean; configured: boolean; authenticated: boolean }
export interface LiveStatus { configured: boolean; environment: string }

export class ApiError extends Error {}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("fpl:auth"));
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail
        : Array.isArray(body.detail) ? body.detail.map((d: { msg: string }) => d.msg).join("; ")
        : msg;
    } catch { /* not JSON */ }
    throw new ApiError(msg);
  }
  return res.json() as Promise<T>;
}

const qs = (params: Record<string, unknown>) => {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => u.append(k, String(x)));
    else u.append(k, String(v));
  }
  const s = u.toString();
  return s ? `?${s}` : "";
};

const post = <T,>(path: string, body: unknown) =>
  req<T>(path, { method: "POST", body: JSON.stringify(body) });

export const api = {
  health: () => req<{ status: string; demo: boolean; mode: string; database_ready?: boolean }>("/health"),
  authStatus: () => req<AuthStatus>("/auth/status"),
  login: (password: string) => post<{ ok: boolean }>("/auth/login", { password }),
  logout: () => post<{ ok: boolean }>("/auth/logout", {}),
  liveStatus: () => req<LiveStatus>("/live/status"),
  liveSession: (pair: string) => post<{ session: Session }>("/live/sessions", { pair }),
  liveRefresh: (sid: string) => post<{ session: Session; resolved: Prediction[] }>(`/live/sessions/${sid}/refresh`, {}),
  autopilotRun: (sid: string, b: Partial<AutopilotSettings> & { budget_seconds?: number }) =>
    post<AutopilotChunk>(`/replay/sessions/${sid}/autopilot/run`, b),
  pairs: () => req<PairInfo[]>("/pairs"),

  sessions: () => req<Session[]>("/replay/sessions"),
  createSession: (b: { pair: string; start: string; end: string; step_timeframe: Timeframe; name?: string }) =>
    post<Session>("/replay/sessions", b),
  candles: (sid: string, timeframe: Timeframe, lookback = 300) =>
    req<Candle[]>(`/replay/sessions/${sid}/candles${qs({ timeframe, lookback })}`),
  step: (sid: string, bars: number) =>
    post<{ session: Session; resolved: Prediction[] }>(`/replay/sessions/${sid}/step`, { bars }),
  jump: (sid: string, to: string) =>
    post<{ session: Session; resolved: Prediction[] }>(`/replay/sessions/${sid}/jump`, { to }),

  predictions: (sid: string) => req<Prediction[]>(`/replay/sessions/${sid}/predictions`),
  predict: (sid: string, b: {
    timeframe: Timeframe; horizon_bars: number; p_up: number; target?: number | null;
    stop?: number | null; rationale?: string; tags?: string[];
  }) => post<Prediction>(`/replay/sessions/${sid}/predictions`, b),
  score: (sid?: string) => req<Score>(sid ? `/replay/sessions/${sid}/score` : "/replay/score"),

  patterns: (sid: string, p: { timeframe: Timeframe; window: number; horizon: number; k: number; regime_filter: boolean }) =>
    req<PatternResult>(`/replay/sessions/${sid}/patterns${qs(p)}`),
  regime: (sid: string, timeframe: Timeframe) =>
    req<Regime>(`/replay/sessions/${sid}/regime${qs({ timeframe })}`),
  confluence: (sid: string, with_patterns = false) =>
    req<Confluence>(`/replay/sessions/${sid}/confluence${qs({ with_patterns })}`),
  calibrated: (sid: string, p_up: number) =>
    req<{ raw_p_up: number; calibrated_p_up: number; map: { fitted: boolean; note: string } }>(
      `/replay/sessions/${sid}/calibration/adjust${qs({ p_up })}`),

  session: (sid: string) => req<Session>(`/replay/sessions/${sid}`),

  calibration: (p: { tag?: string; pair?: string }) => req<CalibrationReport>(`/calibration${qs(p)}`),
  correlation: (p: { pairs: string[]; timeframe: Timeframe; as_of?: string; window?: number }) =>
    req<CorrelationReport>(`/analysis/correlation${qs(p)}`),
  exposure: (b: { positions: { pair: string; direction: "up" | "down"; size: number }[];
                  timeframe: Timeframe; as_of?: string }) =>
    post<ExposureResult>("/analysis/exposure", b),
};

export const pipSize = (pair: string) => (pair.toUpperCase().endsWith("JPY") ? 0.01 : 0.0001);
export const priceDigits = (pair: string) => (pair.toUpperCase().endsWith("JPY") ? 3 : 5);
export const toUnix = (iso: string) => Math.floor(new Date(iso).getTime() / 1000);
export const fmtTime = (iso: string | null | undefined) =>
  iso ? new Date(iso).toISOString().replace("T", " ").slice(0, 16) + " UTC" : "—";
export const fmtPrice = (pair: string, x: number | null | undefined) =>
  x === null || x === undefined ? "—" : x.toFixed(priceDigits(pair));
/** "▲ 65%" / "▼ 65%": the call's direction and how confident it is in that direction. */
export const callLabel = (p: { direction: "up" | "down"; confidence: number }) =>
  `${p.direction === "up" ? "▲" : "▼"} ${Math.round(p.confidence * 100)}%`;
export const isLive = (s: Session | null | undefined) => !!s && s.name.startsWith("LIVE · ");
/** Timeframes the stored data can build (a stored tf must divide it). */
export const availableTimeframes = (info?: PairInfo): Timeframe[] => {
  if (!info) return TIMEFRAMES;
  const stored = info.timeframes.map((t) => TF_SECONDS[t as Timeframe]).filter(Boolean);
  return TIMEFRAMES.filter((t) => stored.some((b) => TF_SECONDS[t] % b === 0));
};
export const pct = (x: number | null | undefined, digits = 0) =>
  x === null || x === undefined ? "—" : `${(x * 100).toFixed(digits)}%`;
