import { useEffect, useRef } from "react";
import {
  createChart, ColorType, CrosshairMode, LineStyle,
  type IChartApi, type ISeriesApi, type IPriceLine, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { type Candle, type PatternResult, type Prediction, type Timeframe, TF_SECONDS, pipSize, priceDigits, toUnix } from "../api";

interface Props {
  pair: string;
  timeframe: Timeframe;
  candles: Candle[];
  predictions: Prediction[];
  pattern: PatternResult | null;
  showMatches: number;
}

const COLORS = {
  bg: "#0f1419", grid: "#1c2430", text: "#9aa7b4", up: "#26a69a", down: "#ef5350",
  match: "rgba(120, 160, 255, 0.28)", median: "#f5c542", band: "rgba(245, 197, 66, 0.55)",
};

export function PriceChart({ pair, timeframe, candles, predictions, pattern, showMatches }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const candleSeries = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const overlays = useRef<ISeriesApi<"Line">[]>([]);
  const priceLines = useRef<IPriceLine[]>([]);
  const lastKey = useRef("");

  // create once
  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
      layout: { background: { type: ColorType.Solid, color: COLORS.bg }, textColor: COLORS.text },
      grid: { vertLines: { color: COLORS.grid }, horzLines: { color: COLORS.grid } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: COLORS.grid },
      timeScale: { borderColor: COLORS.grid, timeVisible: true, secondsVisible: false, rightOffset: 8 },
      autoSize: true,
    });
    candleSeries.current = c.addCandlestickSeries({
      upColor: COLORS.up, downColor: COLORS.down, wickUpColor: COLORS.up, wickDownColor: COLORS.down,
      borderVisible: false,
    });
    chart.current = c;
    return () => { c.remove(); chart.current = null; };
  }, []);

  // candles
  useEffect(() => {
    const s = candleSeries.current;
    if (!s) return;
    const digits = priceDigits(pair);
    s.applyOptions({ priceFormat: { type: "price", precision: digits, minMove: 1 / 10 ** digits } });
    s.setData(candles.map((c) => ({ ...c, time: c.time as UTCTimestamp })));
    const key = `${pair}-${timeframe}`;
    if (key !== lastKey.current && candles.length) {
      chart.current?.timeScale().fitContent();
      lastKey.current = key;
    }
  }, [candles, pair, timeframe]);

  // predictions: markers + target/stop lines for open ones
  useEffect(() => {
    const s = candleSeries.current;
    if (!s) return;
    priceLines.current.forEach((l) => s.removePriceLine(l));
    priceLines.current = [];
    const tf = TF_SECONDS[timeframe];
    const first = candles[0]?.time ?? 0;
    const last = candles[candles.length - 1]?.time ?? 0;
    const align = (iso: string) => Math.floor((toUnix(iso) - 1) / tf) * tf; // bar containing that moment
    const markers: SeriesMarker<Time>[] = [];
    for (const p of predictions) {
      const t = align(p.entry_time);
      if (t >= first && t <= last) {
        markers.push({
          time: t as UTCTimestamp, position: p.direction === "up" ? "belowBar" : "aboveBar",
          color: p.direction === "up" ? COLORS.up : COLORS.down,
          shape: p.direction === "up" ? "arrowUp" : "arrowDown",
          text: `${Math.round(p.confidence * 100)}%`,
        });
      }
      if (p.status === "resolved" && p.exit_time) {
        const te = align(p.exit_time);
        if (te >= first && te <= last) {
          const win = (p.return_pips ?? 0) > 0;
          markers.push({ time: te as UTCTimestamp, position: "inBar", color: win ? "#7CFC9A" : "#ff8a80",
                         shape: "circle", text: `${(p.return_pips ?? 0) > 0 ? "+" : ""}${p.return_pips}p` });
        }
      }
      if (p.status === "open") {
        if (p.target) priceLines.current.push(s.createPriceLine({
          price: p.target, color: COLORS.up, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: "target" }));
        if (p.stop) priceLines.current.push(s.createPriceLine({
          price: p.stop, color: COLORS.down, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: "stop" }));
        priceLines.current.push(s.createPriceLine({
          price: p.entry_price, color: "#8899aa", lineStyle: LineStyle.Dotted, lineWidth: 1, axisLabelVisible: false, title: "entry" }));
      }
    }
    markers.sort((a, b) => (a.time as number) - (b.time as number));
    s.setMarkers(markers);
  }, [predictions, candles, timeframe]);

  // pattern overlays projected forward from the last candle
  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    overlays.current.forEach((o) => c.removeSeries(o));
    overlays.current = [];
    if (!pattern || !candles.length || pattern.timeframe !== timeframe) return;
    const last = candles[candles.length - 1];
    const tf = TF_SECONDS[timeframe];
    const pip = pipSize(pair);
    const t0 = last.time;
    const line = (vals: number[], color: string, width: 1 | 2 | 3, style = LineStyle.Solid) => {
      const s = c.addLineSeries({ color, lineWidth: width, lineStyle: style, priceLineVisible: false,
                                  lastValueVisible: false, crosshairMarkerVisible: false });
      s.setData([{ time: t0 as UTCTimestamp, value: last.close },
                 ...vals.map((v, i) => ({ time: (t0 + (i + 1) * tf) as UTCTimestamp, value: last.close + v * pip }))]);
      overlays.current.push(s);
    };
    pattern.matches.slice(0, showMatches).forEach((m) => line(m.forward_pips, COLORS.match, 1));
    if (pattern.per_horizon.length) {
      line(pattern.per_horizon.map((h) => h.p25_pips), COLORS.band, 1, LineStyle.Dashed);
      line(pattern.per_horizon.map((h) => h.p75_pips), COLORS.band, 1, LineStyle.Dashed);
      line(pattern.per_horizon.map((h) => h.median_pips), COLORS.median, 3);
    }
  }, [pattern, candles, timeframe, pair, showMatches]);

  return <div ref={box} className="chart" />;
}
