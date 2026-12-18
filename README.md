# Forex Pattern Lab — decision-support web app

FastAPI + TimescaleDB backend, React + TypeScript + TradingView Lightweight
Charts frontend. Replay history without lookahead, search for similar past
patterns, log probabilistic predictions, and find out honestly whether they work.

> Decision support only. Not financial advice. Nothing here places trades.

## Quick start: try it in 2 minutes (no database)

**Windows:** install [Python 3.10+](https://www.python.org/downloads/) (tick "Add python.exe to PATH")
and [Node.js LTS](https://nodejs.org/), then double-click **`run-demo.bat`**.
**macOS/Linux:** `./run-demo.sh`.

Or by hand, in two terminals:

```
# 1. backend with built-in synthetic demo data
cd backend
python -m venv .venv && .venv\Scripts\activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
set FOREX_DEMO=1                                   # PowerShell: $env:FOREX_DEMO="1"   macOS/Linux: export FOREX_DEMO=1
uvicorn app.main:app --port 8000

# 2. frontend (needs Node 18+)
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Click **+ New session**, then **Create**, then use
**Find similar**, log a prediction, and step forward with **+6 H1** or the → key.

Demo data is a correlated random walk for EURUSD, GBPUSD, USDCHF and USDJPY.
It has no real edge, so expect "no skill" scores. That's the honest answer.
Demo sessions live in memory and disappear when the backend restarts.

## Online (Vercel + Neon), with password login and live OANDA data

The repo deploys to Vercel as one project. `server.py` serves the API under `/api`,
and `public/` (the built frontend, via `cd frontend && npm run build`) is served at `/`.

1. **Database:** in the Vercel project, open Storage, then Create Database and choose **Neon**
   (free; pick the Washington, D.C. / us-east region, near the functions). This sets `DATABASE_URL`.
2. **Password:** under Settings, then Environment Variables, add `APP_PASSWORD`. Without it the
   hosted app stays locked. Changing it logs out every device.
3. **Your data:** double-click **`upload-to-cloud.bat`** and paste the Neon connection string
   (Storage, then your database, then show secret). It uploads 15-minute and 1-hour candles
   (small enough for Neon's free 0.5 GB) and your local journal. Re-run it after
   `load-real-data.bat` to add new months.
4. **Live market (optional):** create a free OANDA practice account, generate an API token,
   then add `OANDA_API_TOKEN` (and `OANDA_ENV=practice`) in Vercel and redeploy. On the Replay
   screen, choose *Live market…* and then *Go live*. A live session pulls the newest finished
   candles every minute, and its clock is "now", so predictions are graded as real candles arrive.
5. Redeploy after changing settings (Deployments, then ⋯, then Redeploy).

Online, the autopilot runs in ~15-second chunks: the page keeps requesting more until
it's done, so keep the tab open. Results are identical however a run is chunked (tested).

## Real price data (Windows, no Docker needed)

1. Double-click **`load-real-data.bat`**. It downloads free 1-minute history
   from HistData.com for EURUSD, GBPUSD, USDJPY and USDCHF, about the last 5 years.
   That's roughly 150–250 MB and takes 10–30 minutes. You can re-run it any time
   to fetch new months; files already downloaded are reused.
2. Double-click **`run-app.bat`** to use the app on that data.

The data is stored in `backend\data\candles` as 5-minute and 1-hour candles.
M15, H4 and D1 are built from those. Your replay sessions and predictions are
saved in `backend\data\journal.sqlite`, so they survive restarts. Back that file up.

Other pairs or years: run `load-real-data.bat --pairs AUDUSD EURJPY --from-year 2020`
from a terminal in this folder.

| Mode | Data | Journal | Start with |
|---|---|---|---|
| demo | synthetic, in memory | lost on restart | `run-demo.bat` or `FOREX_MODE=demo` |
| local | HistData files | SQLite file | `run-app.bat` or `FOREX_MODE=local` |
| postgres | TimescaleDB (Docker) | PostgreSQL | `run-docker.bat`, or `docker compose up -d` and then the default mode |

**Docker (TimescaleDB):** with Docker Desktop running, double-click **`run-docker.bat`**.
The first time, it downloads the TimescaleDB image and copies the prices from
`load-real-data.bat` and your local journal into the database. After that it only
copies when you've downloaded new data, and it only *adds* journal entries the
database doesn't have, so it never overwrites. `stop-docker.bat` stops the database;
your data stays in a Docker volume. The PostgreSQL code has integration tests:
`FOREX_TEST_DATABASE_URL=postgresql://forex:forex@localhost:5432/forex_test pytest tests/test_postgres.py`.

Notes on HistData: prices are bid quotes (no spread), timestamps are converted
from fixed EST to UTC, and the current month fills in as HistData publishes it.

The *Setup* section below describes the PostgreSQL/TimescaleDB route, for when
you outgrow local files.

## The app

| Screen | What it does |
|---|---|
| **Replay** | TradingView chart at the replay clock (M5–D1), with step and jump controls. Pattern search overlays each match's path plus the median and middle 50%. Market context panel shows regime and multi-timeframe confluence. The prediction form has a probability slider, "use pattern" and "use calibrated" buttons, optional target/stop, and tags. Prediction markers, target/stop lines and pip results appear on the chart. |
| **Journal** | Hit rate, Brier skill and pips; results per tag (including the automatic regime, volatility and session tags); a table of every prediction. |
| **Calibration** | Verdict, reliability diagram with 95% ranges, overconfidence, automatic correction table, Brier breakdown, rolling Brier. |
| **Correlation** | Correlation heatmap (long-run and recent), breakdown and lead-lag notes, and an exposure check showing net currency exposure and hidden double bets before you approve trades. |

**🤖 Autopilot (backtest):** on the Replay screen, open *Autopilot*, then *Run autopilot*.
The pattern search makes the calls by itself from the replay clock to the session end.
Every few candles it searches, and when the matches lean far enough from 50% it logs a
prediction tagged `autopilot` and `strategy:…`, then steps forward so calls get graded.
You see live progress, hit rate, Brier skill and pips (before spread and costs).
Options: *same regime only*, *only clear edges* (call only when the 95% range excludes
the baseline), and *self-calibrate*. Self-calibration corrects probabilities using
earlier autopilot calls that were already graded by the clock: it learns as it goes,
without lookahead, starting after 30 graded calls. Use a fresh session per run. Manual
controls are paused while it runs. A tested guarantee: results are identical whether or
not data after the session end exists.

Guardrails enforced by the backend, not just the UI:
- no lookahead anywhere
- no backdated predictions
- no predictions while the market is closed: on weekends every call would use the same stale price
- probabilities must be between 1% and 99%

---

# Build log: steps 1–5 (backend)

Price storage (TimescaleDB), loaders for price files, and the one function
every later feature must use to read prices:

```python
from app.data.time_gate import get_data_as_of
df = get_data_as_of(datetime(2024, 3, 5, 14, 30, tzinfo=timezone.utc), "EURUSD", "H1", lookback=500)
```

It returns only candles that had fully **closed** by that time. A candle that
is still forming (e.g. the 14:00 H1 bar at 14:30) is never returned.

## Setup (Windows)

1. Install Docker Desktop and Python 3.11+.
2. In this folder: `docker compose up -d`. This starts TimescaleDB and Redis,
   and the schema in `backend/sql/` is created automatically the first time.
3. Then:
   ```
   cd backend
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   pytest -q
   ```

## Load data

- **Try it offline:** `python -m scripts.ingest synthetic EURUSD --days 60`
  (random-walk data, only for testing the pipeline).
- **Real M1 history (free):** download "Generic ASCII / 1-minute" files from
  histdata.com, then
  `python -m scripts.ingest histdata EURUSD path\to\DAT_ASCII_EURUSD_M1_2024.csv`
  (the loader converts HistData's fixed EST time to UTC).
- **Any other CSV** with timestamp,open,high,low,close[,volume] (bar open times):
  `python -m scripts.ingest csv GBPUSD file.csv --timeframe H1 --tz UTC`

Store the finest data you have (ideally M1). M5 to D1 are built from it on
request, so there's one source of truth.

## Run the API

`uvicorn app.main:app --reload`, then open
http://localhost:8000/candles?pair=EURUSD&timeframe=H4&as_of=2024-02-01T12:00:00Z
(the `time` field is in the format TradingView Lightweight Charts expects).

## Rules for everything that comes next

- Never import `app.data.store` outside `app/data/`. `tests/test_architecture.py` fails the build if you do.
- Replay mode just moves the timestamp passed to `get_data_as_of` forward.
- `tests/test_time_gate.py::test_future_data_never_changes_the_past` is the key
  guard: output at time T must be identical whether or not later data exists.

## Step 2: Replay "time machine" + prediction journal

Pick a stretch of history, step through it candle by candle, and log
predictions as you go. Each one is graded automatically once its time comes.

- **Try it offline first:** `python -m scripts.demo_replay` runs a full replay
  on random data with a toy momentum rule. Its score should hover around
  "no skill", and that's the correct result.
- The API docs at http://localhost:8000/docs let you click through the flow:

| Action | Endpoint |
|---|---|
| Start a session | `POST /replay/sessions` `{"pair":"EURUSD","start":"2024-03-01T00:00:00Z","end":"2024-06-01T00:00:00Z","step_timeframe":"H1"}` |
| See the chart at the replay clock | `GET /replay/sessions/{id}/candles?timeframe=H4` |
| Move forward | `POST /replay/sessions/{id}/step` `{"bars":1}` or `/jump` `{"to":"..."}` |
| Log a prediction | `POST /replay/sessions/{id}/predictions` `{"timeframe":"H1","horizon_bars":6,"p_up":0.65,"target":1.0950,"stop":1.0890,"rationale":"double bottom at support","tags":["double_bottom"]}` |
| Journal | `GET /replay/sessions/{id}/predictions` |
| Score | `GET /replay/sessions/{id}/score` or `GET /replay/score` for everything |

**Rules the engine enforces**
- The clock only moves forward and stops at the session end.
- A prediction is stamped with the replay clock, so it can't be backdated. Its
  entry price is the close of the last fully closed candle.
- `horizon_bars` counts real trading candles, so weekends and gaps are skipped.
  A prediction is graded only once those candles have closed, using data up to
  that point and nothing later.
- If a target and stop are both touched inside the same 1-minute candle, it
  counts as a stop (the conservative assumption).
- `p_up` must be between 1% and 99%. Calls left open when the session ends are voided.

**Reading the score**
- `brier`: 0 is perfect and 0.25 is coin-flipping. `brier_skill` above 0 means
  you beat 50/50.
- `calibration`: your "70% sure" calls should come true about 70% of the time.
  Being overconfident is the most common way to lose money.
- `by_tag`: shows which setups actually work for you.
- `small_sample_warning`: under 50 graded calls, the numbers are mostly noise.
  On random data the same rule scores anywhere from 36% to 63% across samples.

## Step 3: Pattern similarity search (DTW)

"The last N candles look like this. When the market looked like this before,
what happened over the next H candles?"

- `GET /patterns/search?pair=EURUSD&timeframe=H1&window=48&horizon=12&k=30&as_of=...`
- `GET /replay/sessions/{id}/patterns?...` runs the same search at the replay
  clock. Use it to set `p_up` for your journal predictions.

**How it works:** each window of closes is reduced to its shape, scaled to
mean 0 and spread 1, so a 30-pip and a 90-pip version of the same pattern match.
A fast pre-filter shortlists about 1,000 candidates, then DTW re-ranks them.
DTW allows a pattern to be slightly stretched or squeezed in time; the
`band_frac` setting controls how much. Matches never overlap each other or the
current window.

**What you get back**
- `matches`: each match with its dates, distance, the move after it in pips,
  the best move up and worst move down within the horizon, and `path_pips` for
  drawing it over your chart.
- `distribution`: share of matches that went up, with a 95% range; median
  move; quantiles; and `edge_vs_baseline`.
- `baseline`: what happened after *any* window in the same history. A pattern
  only matters if it beats this.
- `per_horizon`: share up and median move after 1..H candles (for a fan chart).
- `suggested_p_up`: the match result pulled towards the baseline, so 6 lucky
  matches can't produce a "90%" call. Use this rather than the raw `p_up`.
- `notes`: warnings, e.g. "not clearly different from the baseline — likely no edge here".

**No lookahead:** a past match only counts if its whole outcome had already
happened by `as_of`. `test_future_data_never_changes_search` proves that adding
later data changes nothing.

**Demo:** `python -m scripts.demo_patterns` (about 30 seconds) lets the search
make the calls during a replay:

| Data | Calls | Hit rate | Brier skill |
|---|---|---|---|
| Random walk | 101 | 48% | -0.06 (no skill: correct) |
| Planted repeating pattern | 299 | 70% | +0.23 (finds the real edge) |

Real markets will sit much closer to the first row than the second. The point
of this tool is to find the rare setups where the 95% range clearly excludes
the baseline, and to prove it in replay before you trust it.

## Step 4: Regimes + multi-timeframe confluence

**Regime tags**, computed for every candle from past data only:
- trend: `trend_up` / `trend_down` (ADX ≥ 25 and the 50-EMA clearly sloping),
  `range` (ADX < 20), or `transition` (in between)
- vol: `low` / `normal` / `high` (ATR as a % of price, ranked against its own last 500 candles)
- session: `asia` / `london` / `overlap` / `new_york` / `off` (H1 and below only; DST not adjusted)

**Where they show up**
- `GET /analysis/regime?pair=EURUSD&timeframe=H1`, and `/replay/sessions/{id}/regime`.
- **Journal:** every prediction is tagged automatically, e.g. `regime:trend_up`,
  `vol:high`, `session:london`. The score's `by_tag` section then shows where a
  setup works and where it fails.
- **Pattern search:** add `&regime_filter=true` to compare only against history
  in the same trend and volatility regime. The baseline is filtered too, so
  "edge vs baseline" stays a fair comparison. Each match reports its own regime.

**Confluence** (`GET /analysis/confluence?pair=EURUSD`, or `/replay/sessions/{id}/confluence`):
M15, H1, H4 and D1 each get trend, momentum and range-position votes. Higher
timeframes count for more. You get an overall score (-1 to +1), a bias (from
strong bearish to strong bullish), an agreement measure and a plain summary
such as "Mixed: bullish on M15, H1; bearish on D1." Add
`&with_patterns=true` to also run the pattern search on each timeframe and
combine the results into `pattern_p_up`. Choose timeframes with
`&timeframes=H1&timeframes=H4`.

**Demo:** `python -m scripts.demo_regimes` (a few seconds). The same V pattern
is planted in trending and ranging stretches. It leads to a rally in trends and
a drop in ranges:

| | Right | Brier |
|---|---|---|
| Search all history | 40% (every ranging V wrong) | 0.284 (worse than a coin flip) |
| Search same regime only | 80% | 0.191 |

The detector isn't perfect: 4 of 15 ranging V's were labelled `trend_up`.
Real markets are messier, which is why the journal's per-regime scores matter
more than any single rule.

## Step 5: Cross-pair correlation + calibration tracking

### Correlation and exposure
- `GET /analysis/correlation?pairs=EURUSD&pairs=GBPUSD&pairs=USDCHF&timeframe=H1`
  (in replay: `/replay/sessions/{id}/correlation?pairs=GBPUSD`). Returns:
  - the long-run correlation matrix and a recent one (last 50 candles)
  - **breakdowns**: pairs whose recent correlation moved 0.4 or more from normal
  - **lead-lag**: e.g. "EURUSD leads GBPUSD by 2 candles", shown only when the
    lagged correlation is clearly stronger than the same-candle one
- `POST /analysis/exposure` with `{"positions":[{"pair":"EURUSD","direction":"up"},{"pair":"USDCHF","direction":"down"}]}`
  adds up your exposure per currency (here USD -2, EUR +1, CHF +1). It warns
  about hidden double bets, such as two positions that are really the same USD
  short, or highly correlated pairs traded in the same effective direction.
  Check this before approving trades.

### Calibration
- `GET /calibration` (filters: `as_of`, `tag`, `pair`). In replay,
  `/replay/sessions/{id}/calibration` uses only predictions graded before the clock.
  - reliability curve: what you said vs what happened, per 10% band, with 95% ranges
  - ECE (average gap between your numbers and reality), Brier and its
    breakdown into reliability, resolution and uncertainty
  - overconfidence (average confidence minus hit rate) and a rolling Brier over time
  - a plain verdict, e.g. "beating a coin flip, overconfident by 8%"
- `GET /calibration/adjust?p_up=0.75` returns a corrected probability, learned
  from your graded history. A slope `a` below 1 means you've been
  overconfident, so it pulls calls towards 50%. It makes no adjustment until you
  have 30 or more graded calls.

**Demo:** `python -m scripts.demo_calibration` (about 25 seconds). On average
the pattern search's confidence matched results, but its 81% calls came true
97% of the time and its 65% calls only 48%. The verdict flags this. The simple
correction only stretches or squeezes probabilities as a whole, so it improved
held-out calls only slightly (Brier 0.2008 → 0.2002). Fixing uneven errors
needs per-setup analysis (use `tag=`), not a global correction.

## Known decisions / TODO

- D1 candles use UTC midnight. Many brokers use the 17:00 New York close; change this before relying on daily patterns.
- Gaps (weekends, missing minutes) produce no bars. They're not filled.
- Prices are mid/close. Spread and slippage aren't modelled yet, so real pips will be worse.
- Regime thresholds (ADX 20/25, slope 0.5 ATR) are standard defaults, not tuned. Check them per pair in replay.
- Exposure treats each position as size 1 unless given. It ignores pip value and leverage differences.
- Frontend has no login. Run it on your own machine only; don't expose port 8000 to the internet.
- Possible next steps: live data feed (broker API), alerting when a setup appears, LLM market-narrative hypotheses, a Docker image for the whole app.
