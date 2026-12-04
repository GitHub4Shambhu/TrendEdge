/**
 * TrendEdge Frontend - Money Flow
 *
 * Estimated dollars flowing into / out of a stock or ETF over the last day,
 * week and month, plus MFI(14), CMF(20) and a 30-day chart of daily net flow.
 * Each day's dollar volume is split by where it closed in its range, so this
 * is an estimate from price and volume — not real order data.
 */

"use client";

import { useEffect, useState } from "react";
import {
  apiClient,
  FlowLabel,
  FlowWindowName,
  MoneyFlowBar,
  MoneyFlowResponse,
  MoneyFlowWindow,
} from "@/lib/api";
import { mockMoneyFlow } from "@/lib/demoData";
import { cn, formatMoneyCompact } from "@/lib/utils";

// Validated (dataviz validator, dark surface): passes lightness, CVD and contrast
export const INFLOW = "#10b981";
export const OUTFLOW = "#ef4444";

export const FLOW_WINDOWS: { key: FlowWindowName; label: string }[] = [
  { key: "day", label: "Day" },
  { key: "week", label: "Week" },
  { key: "month", label: "Month" },
];

const LABEL_TEXT: Record<FlowLabel, string> = {
  STRONG_INFLOW: "Strong inflow",
  INFLOW: "Inflow",
  NEUTRAL: "Neutral",
  OUTFLOW: "Outflow",
  STRONG_OUTFLOW: "Strong outflow",
};

const LABEL_ARROWS: Record<FlowLabel, string> = {
  STRONG_INFLOW: "▲▲",
  INFLOW: "▲",
  NEUTRAL: "–",
  OUTFLOW: "▼",
  STRONG_OUTFLOW: "▼▼",
};

const LABEL_STYLES: Record<FlowLabel, string> = {
  STRONG_INFLOW: "bg-emerald-500/15 text-emerald-400 border-emerald-500/40",
  INFLOW: "bg-emerald-500/10 text-emerald-400 border-emerald-500/25",
  NEUTRAL: "bg-gray-500/15 text-gray-400 border-gray-500/30",
  OUTFLOW: "bg-red-500/10 text-red-400 border-red-500/25",
  STRONG_OUTFLOW: "bg-red-500/15 text-red-400 border-red-500/40",
};

export function flowTextColor(value: number): string {
  if (value > 0) return "text-emerald-400";
  if (value < 0) return "text-red-400";
  return "text-gray-400";
}

export function FlowLabelPill({ label, compact = false }: { label: FlowLabel; compact?: boolean }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10px] font-bold tracking-wide whitespace-nowrap",
        LABEL_STYLES[label]
      )}
      title={LABEL_TEXT[label]}
    >
      <span aria-hidden>{LABEL_ARROWS[label]}</span>
      {compact ? <span className="sr-only">{LABEL_TEXT[label]}</span> : LABEL_TEXT[label].toUpperCase()}
    </span>
  );
}

export function WindowToggle({
  value,
  onChange,
  size = "md",
}: {
  value: FlowWindowName;
  onChange: (w: FlowWindowName) => void;
  size?: "sm" | "md";
}) {
  return (
    <div role="radiogroup" aria-label="Money flow period" className="inline-flex rounded-md bg-gray-800 p-0.5 border border-gray-700">
      {FLOW_WINDOWS.map(({ key, label }) => (
        <button
          key={key}
          role="radio"
          aria-checked={value === key}
          onClick={() => onChange(key)}
          className={cn(
            "rounded font-medium transition-colors",
            size === "sm" ? "px-1.5 py-0.5 text-[10px] normal-case tracking-normal" : "px-3 py-1 text-xs",
            value === key ? "bg-gray-600 text-white" : "text-gray-400 hover:text-white"
          )}
        >
          {size === "sm" ? label[0] : label}
        </button>
      ))}
    </div>
  );
}

function shortDate(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(`${iso}T12:00:00`);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function windowCaption(w: MoneyFlowWindow, inProgress: boolean): string {
  if (w.window === "day") return inProgress ? "Today so far" : `Session of ${shortDate(w.end_date)}`;
  return `${w.days} sessions · ${shortDate(w.start_date)} – ${shortDate(w.end_date)}`;
}

function zscoreText(z: number | null): string {
  if (z === null) return "Not enough history";
  const sign = z > 0 ? "+" : "";
  const note = Math.abs(z) >= 2 ? " · unusual" : Math.abs(z) < 0.5 ? " · typical" : "";
  return `${sign}${z.toFixed(1)}σ${note}`;
}

function mfiNote(mfi: number): string {
  if (mfi >= 80) return " · overbought";
  if (mfi <= 20) return " · oversold";
  return "";
}

// ── 30-day chart ─────────────────────────────────────────────────────────

const CHART_W = 600;
const CHART_H = 150;
const PAD_TOP = 8;
const PAD_BOTTOM = 8;
const GAP = 2;

/** Bar anchored at the zero line with a 4px rounded data-end. */
function barPath(x: number, w: number, zeroY: number, endY: number): string {
  const h = Math.abs(endY - zeroY);
  if (h < 0.5) return `M${x},${zeroY - 0.5}h${w}v1h${-w}Z`;
  const r = Math.min(4, h, w / 2);
  if (endY < zeroY) {
    return `M${x},${zeroY}V${endY + r}Q${x},${endY} ${x + r},${endY}H${x + w - r}Q${x + w},${endY} ${x + w},${endY + r}V${zeroY}Z`;
  }
  return `M${x},${zeroY}V${endY - r}Q${x},${endY} ${x + r},${endY}H${x + w - r}Q${x + w},${endY} ${x + w},${endY - r}V${zeroY}Z`;
}

function FlowChart({ series, highlightDays }: { series: MoneyFlowBar[]; highlightDays: number }) {
  const [hover, setHover] = useState<number | null>(null);
  if (series.length === 0) return null;

  const maxAbs = Math.max(...series.map((b) => Math.abs(b.net_flow)), 1);
  const plotH = CHART_H - PAD_TOP - PAD_BOTTOM;
  const zeroY = PAD_TOP + plotH / 2;
  const slot = CHART_W / series.length;
  const barW = Math.max(slot - GAP, 1);
  const yFor = (v: number) => zeroY - (v / maxAbs) * (plotH / 2);
  const firstHighlighted = series.length - highlightDays;
  const hovered = hover !== null ? series[hover] : null;

  const inflowDays = series.filter((b) => b.net_flow > 0).length;
  const summary = `Daily net money flow, last ${series.length} sessions: ${inflowDays} inflow days, ${
    series.length - inflowDays
  } outflow or flat days. Largest day ${formatMoneyCompact(maxAbs, false)}.`;

  return (
    <div className="relative">
      <div className="flex items-baseline justify-between mb-1">
        <span className="text-xs text-gray-400">Daily net flow · last {series.length} sessions</span>
        <span className="text-[11px] text-gray-500 tabular-nums">±{formatMoneyCompact(maxAbs, false)}</span>
      </div>
      <svg
        viewBox={`0 0 ${CHART_W} ${CHART_H}`}
        className="w-full h-36"
        preserveAspectRatio="none"
        role="img"
        aria-label={summary}
        onMouseLeave={() => setHover(null)}
      >
        <line x1={0} x2={CHART_W} y1={zeroY} y2={zeroY} stroke="#4b5563" strokeWidth={1} vectorEffect="non-scaling-stroke" />
        {series.map((b, i) => {
          const x = i * slot + GAP / 2;
          const active = i >= firstHighlighted;
          return (
            <g key={b.date}>
              <path
                d={barPath(x, barW, zeroY, yFor(b.net_flow))}
                fill={b.net_flow >= 0 ? INFLOW : OUTFLOW}
                opacity={hover === i ? 1 : active ? 0.9 : 0.3}
              />
              {/* Hit target: the whole column, bigger than the bar */}
              <rect
                x={i * slot}
                y={0}
                width={slot}
                height={CHART_H}
                fill="transparent"
                onMouseEnter={() => setHover(i)}
              />
            </g>
          );
        })}
      </svg>
      <div className="flex justify-between text-[11px] text-gray-500 mt-1 tabular-nums">
        <span>{shortDate(series[0].date)}</span>
        <span>{shortDate(series[series.length - 1].date)}</span>
      </div>
      {hovered && hover !== null && (
        <div
          className="pointer-events-none absolute top-6 z-10 -translate-x-1/2 rounded-md border border-gray-700 bg-gray-950/95 px-2.5 py-1.5 text-xs shadow-lg whitespace-nowrap"
          style={{ left: `${Math.min(Math.max(((hover + 0.5) / series.length) * 100, 12), 88)}%` }}
        >
          <div className="text-gray-400">{shortDate(hovered.date)}</div>
          <div className="flex items-center gap-1.5 text-gray-100 font-medium tabular-nums">
            <span
              className="inline-block w-2 h-2 rounded-sm"
              style={{ background: hovered.net_flow >= 0 ? INFLOW : OUTFLOW }}
            />
            {formatMoneyCompact(hovered.net_flow)} net
          </div>
          <div className="text-gray-400 tabular-nums">
            {(hovered.flow_ratio * 100).toFixed(0)}% of {formatMoneyCompact(hovered.dollar_volume, false)} traded
          </div>
        </div>
      )}
    </div>
  );
}

// ── Panel ────────────────────────────────────────────────────────────────

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="flex items-center justify-between py-1.5 text-sm">
      <span className="text-gray-500" title={hint}>
        {label}
      </span>
      <span className="font-medium text-gray-200 tabular-nums">{value}</span>
    </div>
  );
}

export default function MoneyFlow({ symbol, demo = false }: { symbol: string; demo?: boolean }) {
  const [data, setData] = useState<MoneyFlowResponse | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "missing">("loading");
  const [usingMock, setUsingMock] = useState(false);
  const [period, setPeriod] = useState<FlowWindowName>("week");

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      setState("loading");
      if (demo) {
        setData(mockMoneyFlow(symbol));
        setUsingMock(true);
        setState("ready");
        return;
      }
      try {
        const res = await apiClient.getMoneyFlow(symbol);
        if (cancelled) return;
        setData(res);
        setUsingMock(false);
        setState("ready");
      } catch (err) {
        if (cancelled) return;
        if (err instanceof Error && err.message.startsWith("API Error")) {
          setData(null);
          setState("missing");
        } else {
          setData(mockMoneyFlow(symbol));
          setUsingMock(true);
          setState("ready");
        }
      }
    };
    load();
    return () => {
      cancelled = true;
    };
  }, [symbol, demo]);

  const w = data?.[period];
  const inflowShare = w && w.dollar_volume > 0 ? (w.inflow / w.dollar_volume) * 100 : 50;

  return (
    <div className="bg-gray-800/50 rounded-lg border border-gray-700/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div>
          <h4 className="text-sm font-semibold text-emerald-400">
            Money Flow {usingMock && <span className="text-xs font-normal text-yellow-500">(Demo)</span>}
          </h4>
          <p className="text-[11px] text-gray-500">
            Estimated from price &amp; volume: each day&apos;s dollar volume is split by where it closed in its range.
          </p>
        </div>
        <WindowToggle value={period} onChange={setPeriod} />
      </div>

      {state === "loading" && <p className="text-sm text-gray-500 py-6">Loading money flow…</p>}
      {state === "missing" && <p className="text-sm text-gray-500 py-6">No money flow data for {symbol}.</p>}

      {state === "ready" && data && w && (
        <div className="grid grid-cols-1 lg:grid-cols-5 gap-5">
          <div className="lg:col-span-2">
            <div className="flex items-center gap-2 flex-wrap">
              <span className={cn("text-3xl font-bold tabular-nums", flowTextColor(w.net_flow))}>
                {formatMoneyCompact(w.net_flow)}
              </span>
              <FlowLabelPill label={w.label} />
            </div>
            <p className="text-xs text-gray-500 mt-1">
              Net flow · {windowCaption(w, data.session_in_progress)}
            </p>

            {/* Inflow / outflow split */}
            <div className="mt-4" aria-label={`Inflow ${inflowShare.toFixed(0)}% of dollar volume`}>
              <div className="flex h-2.5 rounded-full overflow-hidden gap-0.5 bg-gray-900">
                <div style={{ width: `${inflowShare}%`, background: INFLOW }} className="rounded-l-full" />
                <div style={{ width: `${100 - inflowShare}%`, background: OUTFLOW }} className="rounded-r-full" />
              </div>
              <div className="flex justify-between text-xs mt-1.5 tabular-nums">
                <span className="text-gray-300">
                  <span className="inline-block w-2 h-2 rounded-sm mr-1" style={{ background: INFLOW }} />
                  In {formatMoneyCompact(w.inflow, false)}
                </span>
                <span className="text-gray-300">
                  Out {formatMoneyCompact(w.outflow, false)}
                  <span className="inline-block w-2 h-2 rounded-sm ml-1" style={{ background: OUTFLOW }} />
                </span>
              </div>
            </div>

            <div className="mt-3 divide-y divide-gray-700/50">
              <Stat
                label="Flow ratio"
                value={`${w.flow_ratio >= 0 ? "+" : ""}${(w.flow_ratio * 100).toFixed(1)}%`}
                hint="Net flow as a share of all dollars traded in the period"
              />
              <Stat
                label="vs 1-year normal"
                value={zscoreText(w.zscore)}
                hint="How this period's flow ratio compares with every same-length period over the past year"
              />
              <Stat
                label="MFI (14)"
                value={data.mfi_14 !== null ? `${data.mfi_14.toFixed(0)}${mfiNote(data.mfi_14)}` : "—"}
                hint="Money Flow Index: volume-weighted RSI. Above 80 overbought, below 20 oversold"
              />
              <Stat
                label="CMF (20)"
                value={data.cmf_20 !== null ? `${data.cmf_20 >= 0 ? "+" : ""}${data.cmf_20.toFixed(2)}` : "—"}
                hint="Chaikin Money Flow over 20 days, −1 to +1. Above 0 = accumulation"
              />
            </div>
          </div>

          <div className="lg:col-span-3">
            <FlowChart series={data.series} highlightDays={w.days} />
          </div>
        </div>
      )}
    </div>
  );
}
