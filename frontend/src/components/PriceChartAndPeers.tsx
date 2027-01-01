import { useMemo, useState } from "react";
import { TrendingDown, TrendingUp } from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { FundamentalsData } from "../types";

interface PriceChartAndPeersProps {
  data: FundamentalsData;
}

type RangeKey = "1M" | "3M" | "6M" | "1Y";

const RANGE_DAYS: Record<RangeKey, number> = {
  "1M": 22,
  "3M": 63,
  "6M": 126,
  "1Y": 260,
};

export function fmtRatio(val?: number | null): string {
  return val == null ? "—" : `${val.toFixed(1)}x`;
}

export function fmtPct(val?: number | null): string {
  return val == null ? "—" : `${(val * 100).toFixed(1)}%`;
}

export function fmtCap(val?: number | null, currency = "USD"): string {
  if (val == null) return "—";
  const prefix = currency === "USD" ? "$" : `${currency} `;
  if (Math.abs(val) >= 1e12) return `${prefix}${(val / 1e12).toFixed(2)}T`;
  if (Math.abs(val) >= 1e9) return `${prefix}${(val / 1e9).toFixed(1)}B`;
  if (Math.abs(val) >= 1e6) return `${prefix}${(val / 1e6).toFixed(0)}M`;
  return `${prefix}${val.toLocaleString()}`;
}

export function PriceChartAndPeers({ data }: PriceChartAndPeersProps) {
  const [range, setRange] = useState<RangeKey>("1Y");
  const fullHistory = data.price_history_1y;

  const visibleHistory = useMemo(() => {
    if (fullHistory.length <= RANGE_DAYS[range]) return fullHistory;
    return fullHistory.slice(-RANGE_DAYS[range]);
  }, [fullHistory, range]);

  const firstClose = visibleHistory[0]?.close;
  const lastClose = visibleHistory[visibleHistory.length - 1]?.close;
  const periodReturn =
    firstClose && lastClose && firstClose > 0 ? (lastClose - firstClose) / firstClose : null;
  const isPositive = (periodReturn ?? 0) >= 0;
  const strokeColor = isPositive ? "#059669" : "#e11d48";

  const periodHigh = useMemo(
    () => (visibleHistory.length ? Math.max(...visibleHistory.map((p) => p.high)) : null),
    [visibleHistory]
  );
  const periodLow = useMemo(
    () => (visibleHistory.length ? Math.min(...visibleHistory.map((p) => p.low)) : null),
    [visibleHistory]
  );

  const metrics = data.metrics;
  const medians = data.peer_medians;
  const currencyPrefix = metrics.currency === "USD" ? "$" : `${metrics.currency} `;

  return (
    <div className="space-y-6">
      {/* Interactive Price Chart */}
      {fullHistory.length >= 2 && (
        <div className="rounded-2xl border border-stone-200/90 bg-white p-6 shadow-2xs">
          <div className="mb-5 flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
                Market Performance
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-3">
                {metrics.current_price != null && (
                  <span className="font-mono text-2xl font-bold tabular-nums text-stone-900">
                    {currencyPrefix}
                    {metrics.current_price.toFixed(2)}
                  </span>
                )}
                {periodReturn != null && (
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-mono text-xs font-semibold tabular-nums ${
                      isPositive
                        ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                        : "bg-rose-50 text-rose-700 ring-1 ring-rose-200"
                    }`}
                  >
                    {isPositive ? (
                      <TrendingUp className="h-3.5 w-3.5" />
                    ) : (
                      <TrendingDown className="h-3.5 w-3.5" />
                    )}
                    {isPositive ? "+" : ""}
                    {(periodReturn * 100).toFixed(1)}% ({range})
                  </span>
                )}
              </div>
            </div>

            {/* Range Selector Pills */}
            <div className="flex items-center gap-1 rounded-xl border border-stone-200 bg-stone-50 p-1">
              {(["1M", "3M", "6M", "1Y"] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setRange(key)}
                  className={`rounded-lg px-2.5 py-1 font-mono text-xs font-semibold transition ${
                    range === key
                      ? "bg-white text-stone-900 shadow-2xs ring-1 ring-stone-200"
                      : "text-stone-500 hover:text-stone-800"
                  }`}
                >
                  {key}
                </button>
              ))}
            </div>
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={visibleHistory} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="priceFillEditorial" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor={strokeColor} stopOpacity={0.2} />
                    <stop offset="95%" stopColor={strokeColor} stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#e7e5e4" vertical={false} />
                <XAxis
                  dataKey="date"
                  tick={{ fill: "#78716c", fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                  minTickGap={40}
                />
                <YAxis
                  domain={["auto", "auto"]}
                  tick={{ fill: "#78716c", fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                  width={56}
                  tickFormatter={(v: number) => `${currencyPrefix}${v.toFixed(0)}`}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#0e1318",
                    borderColor: "#292524",
                    borderRadius: "10px",
                    fontSize: "12px",
                    color: "#f5f5f4",
                    boxShadow: "0 10px 25px rgba(0,0,0,0.2)",
                  }}
                  labelStyle={{ color: "#a8a29e", marginBottom: "4px", fontFamily: "JetBrains Mono" }}
                  formatter={(value: number) => [`${currencyPrefix}${value.toFixed(2)}`, "Close"]}
                />
                <Area
                  type="monotone"
                  dataKey="close"
                  stroke={strokeColor}
                  strokeWidth={2.2}
                  fill="url(#priceFillEditorial)"
                  dot={false}
                  activeDot={{ r: 4, fill: strokeColor, stroke: "#fff", strokeWidth: 2 }}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>

          {/* Range High / Low Strip */}
          {periodHigh != null && periodLow != null && (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-4 border-t border-stone-100 pt-3.5 text-xs text-stone-500">
              <div className="flex flex-wrap items-center gap-6">
                <span>
                  {range} Low:{" "}
                  <strong className="font-mono tabular-nums text-stone-800">
                    {currencyPrefix}
                    {periodLow.toFixed(2)}
                  </strong>
                </span>
                <span>
                  {range} High:{" "}
                  <strong className="font-mono tabular-nums text-stone-800">
                    {currencyPrefix}
                    {periodHigh.toFixed(2)}
                  </strong>
                </span>
              </div>
              <span className="text-[11px] text-stone-400">Daily close · Source: Yahoo Finance</span>
            </div>
          )}
        </div>
      )}

      {/* Peer Comparison Table */}
      <div className="overflow-hidden rounded-2xl border border-stone-200/90 bg-white shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200/80 px-6 py-4">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
              Relative Valuation &amp; Profitability
            </div>
            <h3 className="font-serif-editorial mt-0.5 text-lg font-semibold text-stone-900">
              Sector Peer Benchmark
            </h3>
          </div>
          <span className="rounded-full bg-stone-100 px-2.5 py-1 text-[11px] font-medium text-stone-600">
            Medians computed deterministically in Python
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-stone-200/80 bg-[#FAF9F6] text-[10px] font-semibold uppercase tracking-[0.12em] text-stone-500">
              <tr>
                <th className="px-6 py-3">Company</th>
                <th className="px-3 py-3 text-right">Mkt Cap</th>
                <th className="px-3 py-3 text-right">P/E</th>
                <th className="px-3 py-3 text-right">Fwd P/E</th>
                <th className="px-3 py-3 text-right">Rev YoY</th>
                <th className="px-3 py-3 text-right">Gross Mgn</th>
                <th className="px-3 py-3 text-right">Op Mgn</th>
                <th className="px-3 py-3 text-right">ROE</th>
                <th className="px-6 py-3 text-right">Debt/Eq</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100 tabular-nums">
              {/* Target Row */}
              <tr className="bg-teal-50/55 font-semibold text-stone-900">
                <td className="border-l-[3px] border-l-teal-600 px-6 py-3.5">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-bold text-teal-900">
                      {metrics.ticker}
                    </span>
                    <span className="rounded-md bg-teal-700 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-white">
                      Target
                    </span>
                  </div>
                </td>
                <td className="px-3 py-3.5 text-right font-mono">
                  {fmtCap(metrics.market_cap, metrics.currency)}
                </td>
                <td className="px-3 py-3.5 text-right font-mono">{fmtRatio(metrics.pe_ratio)}</td>
                <td className="px-3 py-3.5 text-right font-mono">{fmtRatio(metrics.forward_pe)}</td>
                <td className="px-3 py-3.5 text-right font-mono">
                  {fmtPct(metrics.revenue_growth_yoy)}
                </td>
                <td className="px-3 py-3.5 text-right font-mono">{fmtPct(metrics.gross_margin)}</td>
                <td className="px-3 py-3.5 text-right font-mono">
                  {fmtPct(metrics.operating_margin)}
                </td>
                <td className="px-3 py-3.5 text-right font-mono">
                  {fmtPct(metrics.return_on_equity)}
                </td>
                <td className="px-6 py-3.5 text-right font-mono">
                  {fmtRatio(metrics.debt_to_equity)}
                </td>
              </tr>

              {/* Peer Rows */}
              {data.peers.map((peer) => (
                <tr key={peer.ticker} className="text-stone-700 transition hover:bg-stone-50">
                  <td className="px-6 py-3">
                    <div className="font-mono text-xs font-semibold text-stone-900">
                      {peer.ticker}
                    </div>
                    {peer.company_name && (
                      <div className="max-w-[160px] truncate text-[11px] text-stone-400">
                        {peer.company_name}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-3 text-right font-mono">
                    {fmtCap(peer.market_cap, peer.currency)}
                  </td>
                  <td className="px-3 py-3 text-right font-mono">{fmtRatio(peer.pe_ratio)}</td>
                  <td className="px-3 py-3 text-right font-mono">{fmtRatio(peer.forward_pe)}</td>
                  <td className="px-3 py-3 text-right font-mono">
                    {fmtPct(peer.revenue_growth_yoy)}
                  </td>
                  <td className="px-3 py-3 text-right font-mono">{fmtPct(peer.gross_margin)}</td>
                  <td className="px-3 py-3 text-right font-mono">{fmtPct(peer.operating_margin)}</td>
                  <td className="px-3 py-3 text-right font-mono">{fmtPct(peer.return_on_equity)}</td>
                  <td className="px-6 py-3 text-right font-mono">{fmtRatio(peer.debt_to_equity)}</td>
                </tr>
              ))}

              {/* Peer Median Row */}
              {Object.keys(medians).length > 0 && (
                <tr className="border-t-2 border-stone-200 bg-[#FAF9F6] font-semibold text-stone-800">
                  <td className="px-6 py-3.5 text-xs uppercase tracking-wider text-stone-500">
                    Peer Median
                  </td>
                  <td className="px-3 py-3.5 text-right font-mono text-stone-400">—</td>
                  <td className="px-3 py-3.5 text-right font-mono">{fmtRatio(medians.pe_ratio)}</td>
                  <td className="px-3 py-3.5 text-right font-mono">{fmtRatio(medians.forward_pe)}</td>
                  <td className="px-3 py-3.5 text-right font-mono">
                    {fmtPct(medians.revenue_growth_yoy)}
                  </td>
                  <td className="px-3 py-3.5 text-right font-mono">
                    {fmtPct(medians.gross_margin)}
                  </td>
                  <td className="px-3 py-3.5 text-right font-mono">
                    {fmtPct(medians.operating_margin)}
                  </td>
                  <td className="px-3 py-3.5 text-right font-mono">
                    {fmtPct(medians.return_on_equity)}
                  </td>
                  <td className="px-6 py-3.5 text-right font-mono">
                    {fmtRatio(medians.debt_to_equity)}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
