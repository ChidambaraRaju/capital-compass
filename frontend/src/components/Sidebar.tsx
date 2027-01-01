import { Compass, FileText, Plus, RefreshCw } from "lucide-react";

import type { HealthResponse, ReportSummary } from "../types";

interface SidebarProps {
  reports: ReportSummary[];
  selectedReportId: string | null;
  health: HealthResponse | null;
  loadingReports: boolean;
  onSelectReport: (id: string) => void;
  onNewResearch: () => void;
  onRefreshReports: () => void;
}

const VERDICT_PILL: Record<ReportSummary["verdict"], string> = {
  Invest: "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30",
  Hold: "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30",
  Avoid: "bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/30",
};

export function Sidebar({
  reports,
  selectedReportId,
  health,
  loadingReports,
  onSelectReport,
  onNewResearch,
  onRefreshReports,
}: SidebarProps) {
  return (
    <aside className="flex h-screen w-72 shrink-0 flex-col border-r border-stone-800/80 bg-[#0E1318] text-stone-200">
      {/* Brand Masthead */}
      <div className="px-5 pb-4 pt-5">
        <button
          type="button"
          onClick={onNewResearch}
          className="group flex items-center gap-3 text-left"
        >
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-teal-500/25 to-emerald-500/10 text-teal-300 ring-1 ring-teal-400/30 transition group-hover:ring-teal-300/60">
            <Compass className="h-5 w-5" />
          </div>
          <div>
            <div className="font-serif-editorial text-lg font-semibold leading-none tracking-tight text-stone-50">
              Capital Compass
            </div>
            <div className="mt-1 text-[10px] font-medium uppercase tracking-[0.14em] text-stone-400">
              Research Desk
            </div>
          </div>
        </button>

        <button
          type="button"
          onClick={onNewResearch}
          className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl bg-stone-50 px-3.5 py-2.5 text-xs font-semibold text-stone-950 shadow-sm transition hover:bg-teal-50"
        >
          <Plus className="h-4 w-4" />
          New Research Memo
        </button>
      </div>

      {/* Saved Memos Header */}
      <div className="flex items-center justify-between px-5 pb-2 pt-3">
        <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-stone-500">
          Research Archive · {reports.length}
        </span>
        <button
          type="button"
          onClick={onRefreshReports}
          title="Refresh saved reports"
          className="rounded-md p-1 text-stone-500 transition hover:bg-stone-800 hover:text-stone-200"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loadingReports ? "animate-spin" : ""}`} />
        </button>
      </div>

      {/* Saved Memos List */}
      <div className="flex-1 space-y-1.5 overflow-y-auto px-3 pb-4">
        {reports.length === 0 ? (
          <div className="mt-2 rounded-xl border border-dashed border-stone-800 px-4 py-7 text-center">
            <FileText className="mx-auto mb-2 h-5 w-5 text-stone-600" />
            <p className="text-xs text-stone-500">
              Completed investment memos are saved here automatically.
            </p>
          </div>
        ) : (
          reports.map((item) => {
            const active = item.id === selectedReportId;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectReport(item.id)}
                className={`group w-full rounded-xl border px-3.5 py-3 text-left transition ${
                  active
                    ? "border-teal-500/40 bg-teal-500/10"
                    : "border-transparent bg-transparent hover:border-stone-800 hover:bg-stone-900/80"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-sm font-semibold tracking-tight text-stone-100">
                    {item.ticker}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold tracking-wide ${
                      VERDICT_PILL[item.verdict] ?? "bg-stone-800 text-stone-300"
                    }`}
                  >
                    {item.verdict}
                  </span>
                </div>
                <div className="mt-1.5 flex items-center justify-between text-[11px] text-stone-400">
                  <span className="font-mono tabular-nums">{item.confidence}% conviction</span>
                  <span>
                    {new Date(item.created_at).toLocaleDateString(undefined, {
                      month: "short",
                      day: "numeric",
                    })}
                  </span>
                </div>
              </button>
            );
          })
        )}
      </div>

      {/* Infrastructure Status Footer */}
      <div className="border-t border-stone-800/80 bg-black/25 px-5 py-3.5 text-[11px]">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-stone-500">
            Infrastructure
          </span>
          <span
            className={`inline-flex items-center gap-1.5 text-[11px] font-medium ${
              health?.status === "ok"
                ? "text-emerald-400"
                : health
                ? "text-amber-400"
                : "text-stone-500"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                health?.status === "ok"
                  ? "bg-emerald-400"
                  : health
                  ? "bg-amber-400"
                  : "bg-stone-600"
              }`}
            />
            {health ? (health.status === "ok" ? "Operational" : "Degraded") : "Connecting"}
          </span>
        </div>
        <div className="grid grid-cols-3 gap-1.5 text-[10px] text-stone-400">
          {(
            [
              ["Postgres", health?.postgres],
              ["Redis", health?.redis],
              ["Gateway", health?.tensorzero],
            ] as const
          ).map(([label, ok]) => (
            <div
              key={label}
              className="flex items-center gap-1.5 rounded-md bg-stone-900/90 px-2 py-1 ring-1 ring-stone-800"
            >
              <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-emerald-400" : "bg-rose-500"}`} />
              <span className="truncate">{label}</span>
            </div>
          ))}
        </div>
      </div>
    </aside>
  );
}
