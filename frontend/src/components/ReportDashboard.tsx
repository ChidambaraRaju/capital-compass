import { useMemo, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Download,
  ExternalLink,
  MessageSquareQuote,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
  X,
} from "lucide-react";

import { buildReportMarkdown } from "../api";
import type { DebateArgument, EvidenceItem, SavedReport } from "../types";
import { PriceChartAndPeers, fmtCap, fmtPct, fmtRatio } from "./PriceChartAndPeers";

interface ReportDashboardProps {
  saved: SavedReport;
}

const VERDICT_META = {
  Invest: {
    pill: "bg-emerald-700 text-white",
    ring: "#047857",
    track: "#d1fae5",
    label: "INVEST",
  },
  Hold: {
    pill: "bg-amber-600 text-white",
    ring: "#d97706",
    track: "#fef3c7",
    label: "HOLD",
  },
  Avoid: {
    pill: "bg-rose-700 text-white",
    ring: "#be123c",
    track: "#ffe4e6",
    label: "AVOID",
  },
} as const;

const SOURCE_STYLE: Record<EvidenceItem["source_type"], { label: string; badge: string }> = {
  fundamentals: { label: "Fundamentals", badge: "bg-teal-50 text-teal-800 ring-1 ring-teal-200" },
  peers: { label: "Peer Median", badge: "bg-violet-50 text-violet-800 ring-1 ring-violet-200" },
  news: { label: "News", badge: "bg-sky-50 text-sky-800 ring-1 ring-sky-200" },
  web: { label: "Web Research", badge: "bg-amber-50 text-amber-800 ring-1 ring-amber-200" },
};

/** Turn a raw ID like `FIN-NVDA-GROSS-MARGIN` into a clean human pill label. */
function formatCitationLabel(eid: string, item?: EvidenceItem): string {
  if (!item) return eid;
  if (item.source_type === "fundamentals" || item.source_type === "peers") {
    return item.title
      .replace(new RegExp(`^${item.ticker}\\s+`, "i"), "")
      .replace("Peer Median ", "Peer ");
  }
  const suffix = eid.split("-").pop() ?? "";
  return `${SOURCE_STYLE[item.source_type].label} #${suffix}`;
}

function ConfidenceRing({ value, color, track }: { value: number; color: string; track: string }) {
  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (Math.min(100, Math.max(0, value)) / 100) * circumference;

  return (
    <div className="relative flex h-16 w-16 items-center justify-center">
      <svg className="h-16 w-16 -rotate-90" viewBox="0 0 64 64">
        <circle cx="32" cy="32" r={radius} fill="none" stroke={track} strokeWidth="5" />
        <circle
          cx="32"
          cy="32"
          r={radius}
          fill="none"
          stroke={color}
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
        />
      </svg>
      <div className="absolute text-center">
        <div className="font-mono text-sm font-bold leading-none tabular-nums text-stone-900">
          {value}%
        </div>
        <div className="mt-0.5 text-[8px] font-semibold uppercase tracking-wider text-stone-400">
          Conf
        </div>
      </div>
    </div>
  );
}

export function ReportDashboard({ saved }: ReportDashboardProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  const [evidenceFilter, setEvidenceFilter] = useState<"all" | EvidenceItem["source_type"]>("all");

  const report = saved.final_report;
  const verification = report.verification_summary;
  const metrics = saved.fundamentals_data?.metrics;
  const medians = saved.fundamentals_data?.peer_medians ?? {};
  const verdictMeta = VERDICT_META[report.verdict];

  const allEvidence = useMemo(() => Object.values(saved.evidence_store), [saved.evidence_store]);
  const filteredEvidence = useMemo(
    () =>
      evidenceFilter === "all"
        ? allEvidence
        : allEvidence.filter((item) => item.source_type === evidenceFilter),
    [allEvidence, evidenceFilter]
  );
  const activeEvidence = selectedEvidenceId ? saved.evidence_store[selectedEvidenceId] : null;

  const openCitation = (eid: string) => {
    setSelectedEvidenceId(eid);
    setEvidenceFilter("all");
    setDrawerOpen(true);
  };

  const handleExportMarkdown = () => {
    const md = buildReportMarkdown(saved);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${report.ticker}-research-memo.md`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const renderCitationPill = (eid: string) => {
    const item = saved.evidence_store[eid];
    const label = formatCitationLabel(eid, item);
    return (
      <button
        key={eid}
        type="button"
        disabled={!item}
        onClick={() => item && openCitation(eid)}
        title={item ? `${eid}: ${item.title}` : eid}
        className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium transition ${
          item
            ? "border-stone-200 bg-white text-stone-700 shadow-2xs hover:border-teal-500 hover:bg-teal-50 hover:text-teal-900"
            : "border-stone-200 bg-stone-100 text-stone-400"
        }`}
      >
        <span className="h-1.5 w-1.5 rounded-full bg-teal-600" />
        {label}
      </button>
    );
  };

  const renderDebateColumn = (side: "bull" | "bear", arg?: DebateArgument) => {
    const isBull = side === "bull";
    return (
      <div className="flex flex-col rounded-2xl border border-stone-200/90 bg-white shadow-2xs">
        {/* Column Header */}
        <div
          className={`flex items-center justify-between rounded-t-2xl border-b px-6 py-4 ${
            isBull
              ? "border-emerald-200/70 bg-emerald-50/50"
              : "border-rose-200/70 bg-rose-50/50"
          }`}
        >
          <div className="flex items-center gap-2.5">
            <div
              className={`flex h-8 w-8 items-center justify-center rounded-lg ${
                isBull ? "bg-emerald-600 text-white" : "bg-rose-600 text-white"
              }`}
            >
              {isBull ? <TrendingUp className="h-4 w-4" /> : <TrendingDown className="h-4 w-4" />}
            </div>
            <div>
              <h3 className="font-serif-editorial text-lg font-semibold leading-tight text-stone-900">
                {isBull ? "The Bull Case" : "The Bear Case"}
              </h3>
              <p className="text-[11px] text-stone-500">
                {isBull ? "Upside thesis & structural edge" : "Key risks & downside scenarios"}
              </p>
            </div>
          </div>
          {arg && (
            <span className="rounded-full bg-white px-2.5 py-0.5 font-mono text-[11px] font-semibold text-stone-600 ring-1 ring-stone-200">
              {arg.claims.length} {arg.claims.length === 1 ? "claim" : "claims"}
            </span>
          )}
        </div>

        <div className="flex-1 space-y-4 p-6">
          {/* Thesis Pull Quote */}
          <blockquote
            className={`border-l-2 pl-4 font-serif-editorial text-[15px] italic leading-relaxed text-stone-700 ${
              isBull ? "border-emerald-500" : "border-rose-500"
            }`}
          >
            &ldquo;{arg?.thesis ?? (isBull ? report.bull_summary : report.bear_summary)}&rdquo;
          </blockquote>

          {/* Grounded Claims */}
          {arg && arg.claims.length > 0 && (
            <div className="space-y-3 pt-1">
              {arg.claims.map((claim, idx) => (
                <div
                  key={idx}
                  className="rounded-xl border border-stone-200/80 bg-[#FAF9F6] p-4 transition hover:border-stone-300"
                >
                  <div className="flex items-start gap-3">
                    <span
                      className={`mt-0.5 font-mono text-xs font-bold ${
                        isBull ? "text-emerald-700" : "text-rose-700"
                      }`}
                    >
                      0{idx + 1}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="text-[13px] leading-relaxed text-stone-800">
                        {claim.statement}
                      </p>
                      <div className="mt-2.5 flex flex-wrap gap-1.5">
                        {claim.evidence_ids.map(renderCitationPill)}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Caveats */}
          {arg && arg.caveats.length > 0 && (
            <div className="border-t border-stone-100 pt-3">
              <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-stone-400">
                Analyst Caveats
              </div>
              <ul className="space-y-1 text-xs leading-relaxed text-stone-500">
                {arg.caveats.map((c, i) => (
                  <li key={i}>— {c}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    );
  };

  // Compute compact KPI metrics if fundamentals exist
  const kpiCards = metrics
    ? [
        {
          label: "Share Price",
          value:
            metrics.current_price != null
              ? `${metrics.currency === "USD" ? "$" : `${metrics.currency} `}${metrics.current_price.toFixed(2)}`
              : "—",
          sub: metrics.sector ?? "Equity",
        },
        {
          label: "Market Cap",
          value: fmtCap(metrics.market_cap, metrics.currency),
          sub: metrics.industry ? metrics.industry.slice(0, 24) : "Valuation",
        },
        {
          label: "Trailing P/E",
          value: fmtRatio(metrics.pe_ratio),
          sub: medians.pe_ratio != null ? `Peer med: ${fmtRatio(medians.pe_ratio)}` : "Multiple",
        },
        {
          label: "Revenue YoY",
          value: fmtPct(metrics.revenue_growth_yoy),
          sub:
            medians.revenue_growth_yoy != null
              ? `Peer med: ${fmtPct(medians.revenue_growth_yoy)}`
              : "Top-line growth",
        },
        {
          label: "Gross Margin",
          value: fmtPct(metrics.gross_margin),
          sub:
            medians.gross_margin != null
              ? `Peer med: ${fmtPct(medians.gross_margin)}`
              : "Profitability",
        },
        {
          label: "Free Cash Flow",
          value: fmtCap(metrics.free_cash_flow, metrics.currency),
          sub:
            metrics.return_on_equity != null
              ? `ROE: ${fmtPct(metrics.return_on_equity)}`
              : "Cash generation",
        },
      ]
    : [];

  return (
    <div className="mx-auto max-w-5xl space-y-6 pb-16">
      {/* Editorial Investment Memo Masthead */}
      <div className="overflow-hidden rounded-2xl border border-stone-200/90 bg-white shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-6 p-6 md:p-8">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
              <span>Equity Research Memo</span>
              <span>·</span>
              <span>{new Date(report.generated_at).toLocaleDateString(undefined, { dateStyle: "medium" })}</span>
              <span>·</span>
              <span className="text-stone-600">Horizon: {report.time_horizon}</span>
            </div>

            <div className="mt-2 flex flex-wrap items-baseline gap-3">
              <h1 className="font-serif-editorial text-3xl font-bold tracking-tight text-stone-950 md:text-4xl">
                {metrics?.company_name ?? report.ticker}
              </h1>
              <span className="rounded-lg bg-stone-100 px-2.5 py-1 font-mono text-sm font-bold text-stone-700">
                {report.ticker}
              </span>
            </div>

            {/* Trust & Action Bar */}
            <div className="mt-4 flex flex-wrap items-center gap-2.5">
              {verification && (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-teal-50 px-3 py-1 text-xs font-semibold text-teal-800 ring-1 ring-teal-200">
                  <ShieldCheck className="h-3.5 w-3.5 text-teal-700" />
                  {Math.round(verification.verification_rate * 100)}% Fact-Checked (
                  {verification.verified_claims}/{verification.total_claims} claims)
                </span>
              )}
              <button
                type="button"
                onClick={() => {
                  setSelectedEvidenceId(null);
                  setDrawerOpen(true);
                }}
                className="inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-white px-3 py-1 text-xs font-semibold text-stone-700 transition hover:border-teal-500 hover:text-teal-800"
              >
                <BookOpen className="h-3.5 w-3.5" />
                Evidence Store ({allEvidence.length})
              </button>
              <button
                type="button"
                onClick={handleExportMarkdown}
                className="inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-white px-3 py-1 text-xs font-semibold text-stone-700 transition hover:bg-stone-50"
              >
                <Download className="h-3.5 w-3.5" />
                Export .md
              </button>
            </div>
          </div>

          {/* Verdict Stamp + Conviction Ring */}
          <div className="flex items-center gap-4 rounded-2xl border border-stone-200/80 bg-[#FAF9F6] px-5 py-3.5">
            <div className="text-right">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-stone-400">
                Verdict
              </div>
              <div className="mt-1">
                <span
                  className={`inline-block rounded-lg px-3.5 py-1 font-mono text-sm font-bold tracking-wider ${verdictMeta.pill}`}
                >
                  {verdictMeta.label}
                </span>
              </div>
            </div>
            <ConfidenceRing
              value={report.confidence}
              color={verdictMeta.ring}
              track={verdictMeta.track}
            />
          </div>
        </div>

        {/* Custom Question Banner (if user asked one) */}
        {saved.plan?.custom_question && (
          <div className="flex items-start gap-3 border-t border-stone-100 bg-teal-50/50 px-6 py-3.5 text-xs text-teal-950 md:px-8">
            <MessageSquareQuote className="mt-0.5 h-4 w-4 shrink-0 text-teal-700" />
            <div>
              <span className="font-semibold text-teal-800">Focus Question: </span>
              {saved.plan.custom_question}
            </div>
          </div>
        )}

        {/* Warnings / Degraded Sources */}
        {(report.warnings.length > 0 || report.degraded_sources.length > 0) && (
          <div className="border-t border-amber-200/80 bg-amber-50/70 px-6 py-3.5 text-xs text-amber-900 md:px-8">
            <div className="mb-1 flex items-center gap-2 font-semibold text-amber-800">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Verification &amp; Source Notices
            </div>
            <div className="space-y-1">
              {report.warnings.map((w, i) => (
                <p key={`w-${i}`}>• {w}</p>
              ))}
              {report.degraded_sources.map((s, i) => (
                <p key={`s-${i}`}>
                  • <span className="font-mono font-medium">{s.source}</span> ({s.status}):{" "}
                  {s.error_message || "unavailable"}
                </p>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* 6-Tile Financial KPI Strip */}
      {kpiCards.length > 0 && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {kpiCards.map((kpi) => (
            <div
              key={kpi.label}
              className="rounded-xl border border-stone-200/90 bg-white px-4 py-3.5 shadow-2xs"
            >
              <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-stone-400">
                {kpi.label}
              </div>
              <div className="mt-1 font-mono text-lg font-bold tabular-nums text-stone-900">
                {kpi.value}
              </div>
              <div className="mt-0.5 truncate text-[11px] text-stone-500">{kpi.sub}</div>
            </div>
          ))}
        </div>
      )}

      {/* Executive Summary + Numbered Key Drivers & Key Risks */}
      <div className="rounded-2xl border border-stone-200/90 bg-white p-6 shadow-2xs md:p-8">
        <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
          Investment Committee Summary
        </div>
        <p className="mt-3 text-[15px] leading-7 text-stone-800">{report.executive_summary}</p>

        <div className="mt-7 grid gap-6 border-t border-stone-100 pt-6 md:grid-cols-2">
          {report.key_drivers.length > 0 && (
            <div>
              <h3 className="mb-3 flex items-center gap-2 text-xs font-bold uppercase tracking-[0.12em] text-emerald-800">
                <span className="h-2 w-2 rounded-full bg-emerald-600" />
                Key Growth Drivers
              </h3>
              <ol className="space-y-2.5">
                {report.key_drivers.map((d, i) => (
                  <li key={i} className="flex items-start gap-3 text-[13px] leading-relaxed text-stone-700">
                    <span className="font-mono text-xs font-bold text-emerald-700">0{i + 1}</span>
                    <span>{d}</span>
                  </li>
                ))}
              </ol>
            </div>
          )}

          {report.key_risks.length > 0 && (
            <div>
              <h3 className="mb-3 flex items-center gap-2 text-xs font-bold uppercase tracking-[0.12em] text-rose-800">
                <span className="h-2 w-2 rounded-full bg-rose-600" />
                Principal Risks
              </h3>
              <ol className="space-y-2.5">
                {report.key_risks.map((r, i) => (
                  <li key={i} className="flex items-start gap-3 text-[13px] leading-relaxed text-stone-700">
                    <span className="font-mono text-xs font-bold text-rose-700">0{i + 1}</span>
                    <span>{r}</span>
                  </li>
                ))}
              </ol>
            </div>
          )}
        </div>

        {report.evidence_ids.length > 0 && (
          <div className="mt-6 flex flex-wrap items-center gap-1.5 border-t border-stone-100 pt-4">
            <span className="mr-1.5 text-[11px] font-semibold uppercase tracking-wider text-stone-400">
              Primary Citations
            </span>
            {report.evidence_ids.map(renderCitationPill)}
          </div>
        )}
      </div>

      {/* 1Y Interactive Price Chart & Peer Comparison Table */}
      {saved.fundamentals_data && <PriceChartAndPeers data={saved.fundamentals_data} />}

      {/* Side-by-Side Bull vs Bear Adversarial Debate */}
      <div>
        <div className="mb-3.5 flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
              Stage 3 · Adversarial Analysis
            </div>
            <h2 className="font-serif-editorial text-2xl font-semibold text-stone-900">
              Bull vs. Bear Debate
            </h2>
          </div>
          <span className="text-xs text-stone-500">
            Click any citation tag to inspect the underlying source
          </span>
        </div>
        <div className="grid gap-5 lg:grid-cols-2">
          {renderDebateColumn("bull", saved.debate_arguments.bull)}
          {renderDebateColumn("bear", saved.debate_arguments.bear)}
        </div>
      </div>

      {/* Right-Hand Evidence Store Slide-Over Drawer */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-stone-950/45 backdrop-blur-[2px]"
          onClick={() => setDrawerOpen(false)}
        >
          <div
            className="flex h-full w-full max-w-md flex-col border-l border-stone-200 bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Drawer Header */}
            <div className="flex items-center justify-between border-b border-stone-200 bg-[#FAF9F6] px-5 py-4">
              <div>
                <h3 className="font-serif-editorial text-lg font-semibold text-stone-900">
                  Evidence Store
                </h3>
                <p className="text-xs text-stone-500">
                  {allEvidence.length} deterministic ground-truth records
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                className="rounded-lg p-1.5 text-stone-400 transition hover:bg-stone-200/70 hover:text-stone-700"
                aria-label="Close evidence drawer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Highlighted Selected Citation */}
            {activeEvidence && (
              <div className="border-b-2 border-teal-600/20 bg-teal-50/50 p-5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-bold text-teal-900">
                    {activeEvidence.id}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      SOURCE_STYLE[activeEvidence.source_type].badge
                    }`}
                  >
                    {SOURCE_STYLE[activeEvidence.source_type].label}
                  </span>
                </div>
                <h4 className="mt-2 text-sm font-semibold text-stone-900">
                  {activeEvidence.title}
                </h4>
                <p className="mt-2 whitespace-pre-wrap rounded-xl border border-teal-200/70 bg-white p-3.5 text-xs leading-relaxed text-stone-700">
                  {activeEvidence.content}
                </p>
                <div className="mt-3 flex items-center justify-between text-[11px] text-stone-500">
                  <span>
                    {activeEvidence.published_at
                      ? `Published ${new Date(activeEvidence.published_at).toLocaleDateString()}`
                      : `Fetched ${new Date(activeEvidence.fetched_at).toLocaleTimeString()}`}
                  </span>
                  {activeEvidence.url && (
                    <a
                      href={activeEvidence.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-semibold text-teal-700 hover:text-teal-900"
                    >
                      Open Source
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </div>
              </div>
            )}

            {/* Category Filter Tabs */}
            <div className="flex gap-1.5 overflow-x-auto border-b border-stone-100 px-5 py-3">
              {(["all", "fundamentals", "peers", "news", "web"] as const).map((tab) => (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setEvidenceFilter(tab)}
                  className={`shrink-0 rounded-lg px-2.5 py-1 text-[11px] font-semibold capitalize transition ${
                    evidenceFilter === tab
                      ? "bg-stone-900 text-white"
                      : "bg-stone-100 text-stone-600 hover:bg-stone-200"
                  }`}
                >
                  {tab}
                </button>
              ))}
            </div>

            {/* Scrollable Evidence Index */}
            <div className="flex-1 space-y-2.5 overflow-y-auto p-5">
              {filteredEvidence.map((item) => {
                const isSelected = item.id === selectedEvidenceId;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setSelectedEvidenceId(item.id)}
                    className={`w-full rounded-xl border p-3.5 text-left transition ${
                      isSelected
                        ? "border-teal-500 bg-teal-50/40"
                        : "border-stone-200 bg-white hover:border-stone-300 hover:bg-stone-50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-semibold text-stone-700">
                        {item.id}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[9px] font-semibold ${
                          SOURCE_STYLE[item.source_type].badge
                        }`}
                      >
                        {SOURCE_STYLE[item.source_type].label}
                      </span>
                    </div>
                    <div className="mt-1 line-clamp-1 text-xs font-semibold text-stone-900">
                      {item.title}
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-stone-500">
                      {item.content}
                    </p>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
