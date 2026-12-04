/**
 * TrendEdge Frontend - Alert Scorecard
 *
 * How past BULLISH/BEARISH watchlist alerts have performed. A call is held
 * until the symbol's next signal change (closed) or priced live (open).
 * Returns are direction-adjusted: a BEARISH call that fell counts as a win.
 * Calls are also split by whether the week's money flow agreed when they
 * fired, to show whether flow adds anything to the signal.
 */

"use client";

import { useEffect, useState } from "react";
import { apiClient, AlertScorecardResponse, ScoreSummary } from "@/lib/api";
import { cn, formatCurrency, formatPercent, formatRelativeTime, getValueColor } from "@/lib/utils";
import { ConsensusBadge } from "./SignalBadges";

const ROWS = 8;

function Stat({ label, value, className }: { label: string; value: string; className?: string }) {
  return (
    <div className="bg-gray-800/60 rounded-lg px-3 py-2">
      <div className="text-[10px] uppercase tracking-wide text-gray-500">{label}</div>
      <div className={cn("text-lg font-semibold tabular-nums text-white", className)}>{value}</div>
    </div>
  );
}

const FLOW_GROUPS: { key: "agrees" | "contradicts" | "no_flow"; label: string; hint: string }[] = [
  { key: "agrees", label: "Flow agreed", hint: "Inflow behind a BULLISH call, or outflow behind a BEARISH one" },
  { key: "contradicts", label: "Flow contradicted", hint: "Outflow behind a BULLISH call, or inflow behind a BEARISH one" },
  { key: "no_flow", label: "No flow signal", hint: "Neutral week flow, or the call fired before flow was recorded" },
];

function FlowSplit({ byFlow }: { byFlow: AlertScorecardResponse["by_flow"] }) {
  const groups = FLOW_GROUPS.map((g) => ({ ...g, s: byFlow?.[g.key] })).filter(
    (g): g is typeof g & { s: ScoreSummary } => !!g.s && g.s.scored > 0
  );
  if (groups.length === 0) return null;
  return (
    <div className="mb-3">
      <div className="text-[10px] uppercase tracking-wide text-gray-500 mb-1">By money flow when the alert fired</div>
      <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs">
        {groups.map(({ key, label, hint, s }) => (
          <span key={key} title={hint} className="text-gray-400">
            {label}{" "}
            <span className="text-gray-200 font-medium tabular-nums">
              {s.hits}/{s.scored}
              {s.hit_rate !== null && ` · ${s.hit_rate.toFixed(0)}%`}
            </span>
            {s.avg_return_pct !== null && (
              <span className={cn("tabular-nums ml-1", getValueColor(s.avg_return_pct))}>
                {formatPercent(s.avg_return_pct)}
              </span>
            )}
          </span>
        ))}
      </div>
    </div>
  );
}

export default function AlertScorecard({ symbolsKey }: { symbolsKey: string }) {
  const [data, setData] = useState<AlertScorecardResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let active = true;
    const load = () =>
      apiClient
        .getAlertScorecard()
        .then((d) => {
          if (!active) return;
          setData(d);
          setError(null);
        })
        .catch(() => active && setError("Could not load the alert scorecard."));
    load();
    const id = setInterval(load, 5 * 60 * 1000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [symbolsKey]);

  const signals = data ? (showAll ? data.signals : data.signals.slice(0, ROWS)) : [];

  return (
    <div className="border-t border-gray-800 px-4 sm:px-6 py-4">
      <div className="mb-3">
        <h3 className="text-sm font-semibold text-white">🎯 Alert scorecard</h3>
        <p className="text-xs text-gray-500">
          How each BULLISH / BEARISH alert has done since it fired. Returns are direction-adjusted.
        </p>
      </div>

      {error && <p className="text-xs text-red-400 mb-2">{error}</p>}

      {data && data.scored === 0 ? (
        <p className="text-xs text-gray-500">
          No directional alerts to score yet. Once a watchlist ticker flips to BULLISH or BEARISH,
          its result shows up here.
        </p>
      ) : (
        data && (
          <>
            <div className="grid grid-cols-3 gap-2 mb-3">
              <Stat
                label="Hit rate"
                value={data.hit_rate === null ? "—" : `${data.hit_rate.toFixed(0)}%`}
                className={data.hit_rate !== null && data.hit_rate >= 50 ? "text-green-400" : "text-red-400"}
              />
              <Stat
                label="Avg return"
                value={data.avg_return_pct === null ? "—" : formatPercent(data.avg_return_pct)}
                className={getValueColor(data.avg_return_pct ?? 0)}
              />
              <Stat label="Calls scored" value={`${data.hits}/${data.scored}`} />
            </div>

            <FlowSplit byFlow={data.by_flow} />

            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-[10px] uppercase tracking-wide text-gray-500 text-left">
                    <th className="py-1 pr-2 font-medium">Symbol</th>
                    <th className="py-1 pr-2 font-medium">Call</th>
                    <th className="py-1 pr-2 font-medium text-right">Entry</th>
                    <th className="py-1 pr-2 font-medium text-right">Exit / now</th>
                    <th className="py-1 pr-2 font-medium text-right">Return</th>
                    <th className="py-1 font-medium text-right">Fired</th>
                  </tr>
                </thead>
                <tbody>
                  {signals.map((s) => (
                    <tr key={s.event.id} className="border-t border-gray-800/60">
                      <td className="py-1.5 pr-2 font-mono font-bold text-white">{s.event.symbol}</td>
                      <td className="py-1.5 pr-2">
                        <div className="flex items-center gap-1.5">
                          <ConsensusBadge consensus={s.event.current} />
                          <span
                            className={cn(
                              "text-[10px] font-semibold",
                              s.status === "OPEN" ? "text-blue-400" : "text-gray-500"
                            )}
                          >
                            {s.status}
                          </span>
                        </div>
                      </td>
                      <td className="py-1.5 pr-2 text-right tabular-nums text-gray-400">
                        {formatCurrency(s.event.price)}
                      </td>
                      <td className="py-1.5 pr-2 text-right tabular-nums text-gray-400">
                        {formatCurrency(s.exit_price)}
                      </td>
                      <td className={cn("py-1.5 pr-2 text-right tabular-nums font-semibold", getValueColor(s.return_pct))}>
                        {s.correct ? "✓ " : "✗ "}
                        {formatPercent(s.return_pct)}
                      </td>
                      <td className="py-1.5 text-right text-xs text-gray-500">
                        {formatRelativeTime(s.event.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center gap-3 mt-2 text-xs text-gray-500">
              {data.signals.length > ROWS && (
                <button onClick={() => setShowAll((v) => !v)} className="text-gray-400 hover:text-white">
                  {showAll ? "Show fewer" : `Show all ${data.signals.length}`}
                </button>
              )}
              {data.unpriced.length > 0 && <span>No current price for {data.unpriced.join(", ")}</span>}
            </div>
          </>
        )
      )}
    </div>
  );
}
