/**
 * TrendEdge Frontend - Money Flow Leaders
 *
 * Top estimated money inflows and outflows across the scan universe
 * (quick-scan stocks + sector / thematic ETFs) for the last day, week or
 * month. Ranked by net dollars (where the big money went) or by net flow as
 * a share of dollars traded (the most one-sided names, whatever their size).
 */

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  apiClient,
  FlowRankBy,
  FlowWindowName,
  MoneyFlowLeader,
  MoneyFlowLeadersResponse,
} from "@/lib/api";
import { mockMoneyFlowLeaders } from "@/lib/demoData";
import { cn, formatMoneyCompact } from "@/lib/utils";
import { FlowLabelPill, INFLOW, OUTFLOW, WindowToggle } from "./MoneyFlow";

const RANK_OPTIONS: { key: FlowRankBy; label: string; hint: string }[] = [
  { key: "dollars", label: "$", hint: "Rank by net dollars: favours the most-traded names" },
  { key: "ratio", label: "% of volume", hint: "Rank by net flow as a share of dollars traded: favours one-sided flow" },
];

function RankToggle({ value, onChange }: { value: FlowRankBy; onChange: (v: FlowRankBy) => void }) {
  return (
    <div role="radiogroup" aria-label="Rank by" className="inline-flex rounded-md bg-gray-800 p-0.5 border border-gray-700">
      {RANK_OPTIONS.map(({ key, label, hint }) => (
        <button
          key={key}
          role="radio"
          aria-checked={value === key}
          title={hint}
          onClick={() => onChange(key)}
          className={cn(
            "rounded px-3 py-1 text-xs font-medium transition-colors",
            value === key ? "bg-gray-600 text-white" : "text-gray-400 hover:text-white"
          )}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

function LeaderList({
  title,
  color,
  rows,
  rankBy,
  emptyText,
}: {
  title: string;
  color: string;
  rows: MoneyFlowLeader[];
  rankBy: FlowRankBy;
  emptyText: string;
}) {
  const value = (r: MoneyFlowLeader) => Math.abs(rankBy === "dollars" ? r.net_flow : r.flow_ratio);
  const max = Math.max(...rows.map(value), Number.EPSILON);

  return (
    <div className="bg-gray-900/60 rounded-xl border border-gray-800 overflow-hidden">
      <div className="px-4 py-3 border-b border-gray-800 flex items-center gap-2">
        <span className="w-2.5 h-2.5 rounded-sm" style={{ background: color }} />
        <h3 className="text-sm font-semibold text-white">{title}</h3>
      </div>
      {rows.length === 0 ? (
        <p className="px-4 py-8 text-center text-sm text-gray-500">{emptyText}</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-[11px] uppercase tracking-wider text-gray-500">
              <th className="pl-4 pr-2 py-2 font-medium w-8">#</th>
              <th className="px-2 py-2 font-medium">Symbol</th>
              <th className="px-2 py-2 font-medium w-[30%]">
                <span className="sr-only">Relative size</span>
              </th>
              <th className="px-2 py-2 font-medium text-right">Net flow</th>
              <th className="px-2 py-2 font-medium text-right">% of vol</th>
              <th className="pl-2 pr-4 py-2 font-medium" />
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-800/70">
            {rows.map((r, i) => (
              <tr key={r.symbol} className="hover:bg-gray-800/30">
                <td className="pl-4 pr-2 py-2 text-gray-500 tabular-nums">{i + 1}</td>
                <td className="px-2 py-2 whitespace-nowrap">
                  <span className="font-mono font-bold text-white">{r.symbol}</span>
                  {r.asset_type === "etf" && (
                    <span className="ml-1.5 px-1 py-px rounded text-[9px] font-semibold tracking-wide text-sky-300 bg-sky-500/10 border border-sky-500/30">
                      ETF
                    </span>
                  )}
                </td>
                <td className="px-2 py-2" aria-hidden>
                  <div className="h-2 rounded-r bg-gray-800/60">
                    <div
                      className="h-2 rounded-r"
                      style={{ width: `${Math.max((value(r) / max) * 100, 2)}%`, background: color }}
                    />
                  </div>
                </td>
                <td
                  className="px-2 py-2 text-right tabular-nums font-medium text-gray-100 whitespace-nowrap"
                  title={`${formatMoneyCompact(r.dollar_volume, false)} traded`}
                >
                  {formatMoneyCompact(r.net_flow)}
                </td>
                <td className="px-2 py-2 text-right tabular-nums text-gray-300">
                  {r.flow_ratio > 0 ? "+" : ""}
                  {(r.flow_ratio * 100).toFixed(0)}%
                </td>
                <td className="pl-2 pr-4 py-2 text-right">
                  <FlowLabelPill label={r.label} compact />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function MoneyFlowLeaders() {
  const [period, setPeriod] = useState<FlowWindowName>("week");
  const [rankBy, setRankBy] = useState<FlowRankBy>("dollars");
  const [data, setData] = useState<MoneyFlowLeadersResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [useMock, setUseMock] = useState(false);
  // Toggling quickly starts overlapping requests; only the latest may update state
  const latestRequest = useRef(0);

  const load = useCallback(async () => {
    const requestId = ++latestRequest.current;
    const isLatest = () => requestId === latestRequest.current;
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.getMoneyFlowLeaders(period, rankBy);
      if (!isLatest()) return;
      setData(res);
      setUseMock(false);
    } catch (err) {
      if (!isLatest()) return;
      if (err instanceof Error && err.message.startsWith("API Error")) {
        setError("Could not load money flow leaders.");
      } else {
        console.warn("[MoneyFlowLeaders] API unavailable, using demo data:", err);
        setData(mockMoneyFlowLeaders(period, rankBy));
        setUseMock(true);
      }
    } finally {
      if (isLatest()) setLoading(false);
    }
  }, [period, rankBy]);

  useEffect(() => {
    load();
  }, [load]);

  // Describe the data on screen, which lags the toggles while a request is in flight
  const shownWindow = data?.window ?? period;
  const periodText =
    shownWindow === "day"
      ? data?.session_in_progress
        ? "today so far"
        : "last session"
      : shownWindow === "week"
        ? "last 5 sessions"
        : "last 21 sessions";

  return (
    <div className="space-y-3">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <p className="text-xs text-gray-500">
          Estimated from price &amp; volume, {periodText}
          {data && (
            <>
              {" "}· {data.scanned} tickers scanned
              {data.failed.length > 0 && <span title={data.failed.join(", ")}> · {data.failed.length} unavailable</span>}
            </>
          )}
          {useMock && <span className="ml-1.5 text-yellow-500">(Demo)</span>}
        </p>
        <div className="flex items-center gap-2">
          <RankToggle value={rankBy} onChange={setRankBy} />
          <WindowToggle value={period} onChange={setPeriod} />
          <button
            onClick={load}
            disabled={loading}
            aria-label="Refresh money flow leaders"
            className="px-2.5 py-1 rounded-md text-sm bg-gray-800 border border-gray-700 text-gray-400 hover:text-white disabled:opacity-50"
          >
            {loading ? "…" : "↻"}
          </button>
        </div>
      </div>

      {error && <p className="text-sm text-red-400">{error}</p>}

      {!data && loading && <p className="text-sm text-gray-500 py-8 text-center">Scanning money flow…</p>}

      {data && (
        <div className={cn("grid grid-cols-1 lg:grid-cols-2 gap-4 transition-opacity", loading && "opacity-60")}>
          <LeaderList
            title="Top inflows"
            color={INFLOW}
            rows={data.inflows}
            rankBy={data.rank_by}
            emptyText="No tickers with net inflow in this period."
          />
          <LeaderList
            title="Top outflows"
            color={OUTFLOW}
            rows={data.outflows}
            rankBy={data.rank_by}
            emptyText="No tickers with net outflow in this period."
          />
        </div>
      )}
    </div>
  );
}
