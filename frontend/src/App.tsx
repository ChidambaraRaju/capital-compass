import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  ArrowRight,
  GitBranch,
  Scale,
  Search,
  ShieldCheck,
  SlidersHorizontal,
} from "lucide-react";

import {
  fetchHealth,
  fetchReport,
  fetchReports,
  resumeResearchStream,
  startResearchStream,
} from "./api";
import {
  AgentTimeline,
  createInitialTimeline,
  formatNodeDetail,
  type TimelineNode,
} from "./components/AgentTimeline";
import { HitlPlanModal } from "./components/HitlPlanModal";
import { ReportDashboard } from "./components/ReportDashboard";
import { Sidebar } from "./components/Sidebar";
import type {
  HITLPlanDecision,
  HealthResponse,
  HitlInterruptPayload,
  ReportSummary,
  SSEEvent,
  SavedReport,
} from "./types";

const FEATURED_COMPANIES = [
  { ticker: "NVDA", name: "NVIDIA" },
  { ticker: "AAPL", name: "Apple" },
  { ticker: "MSFT", name: "Microsoft" },
  { ticker: "AMZN", name: "Amazon" },
  { ticker: "TSM", name: "TSMC" },
];

const WORKFLOW_PILLARS = [
  {
    icon: SlidersHorizontal,
    title: "HITL Peer Control",
    desc: "Approve or customize sector peers before deep research begins.",
  },
  {
    icon: GitBranch,
    title: "Parallel Research",
    desc: "yfinance fundamentals, Finnhub news, and bounded Tavily web search.",
  },
  {
    icon: Scale,
    title: "Bull vs. Bear Debate",
    desc: "Adversarial theses grounded in deterministic Evidence Store IDs.",
  },
  {
    icon: ShieldCheck,
    title: "Two-Layer Fact-Check",
    desc: "Python ID gate + LLM judge with targeted side-only retries.",
  },
];

const STAGE2_IDS = ["fundamentals", "news", "web_research"];
const STAGE3_IDS = ["bull", "bear"];

export default function App() {
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [loadingReports, setLoadingReports] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);

  // Ticker input form
  const [tickerInput, setTickerInput] = useState("");
  const [customQuestion, setCustomQuestion] = useState("");
  const [autoApprove, setAutoApprove] = useState(false);

  // Active run & streaming state
  const [view, setView] = useState<"home" | "running" | "report">("home");
  const [activeTicker, setActiveTicker] = useState("");
  const [threadId, setThreadId] = useState<string | null>(null);
  const [timeline, setTimeline] = useState<TimelineNode[]>([]);
  const [retryEvents, setRetryEvents] = useState<string[]>([]);
  const [hitlPayload, setHitlPayload] = useState<HitlInterruptPayload | null>(null);
  const [submittingHitl, setSubmittingHitl] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);

  // Loaded report
  const [activeReport, setActiveReport] = useState<SavedReport | null>(null);

  const loadSidebarData = useCallback(async () => {
    setLoadingReports(true);
    try {
      const [list, h] = await Promise.all([
        fetchReports().catch(() => [] as ReportSummary[]),
        fetchHealth().catch(() => null),
      ]);
      setReports(list);
      setHealth(h);
    } finally {
      setLoadingReports(false);
    }
  }, []);

  useEffect(() => {
    void loadSidebarData();
  }, [loadSidebarData]);

  const handleSSEEvent = useCallback(
    (evt: SSEEvent) => {
      if (evt.event === "run_started") {
        setThreadId(evt.data.thread_id);
        setActiveTicker(evt.data.ticker);
        return;
      }

      if (evt.event === "hitl_interrupt") {
        setThreadId(evt.data.thread_id);
        setHitlPayload(evt.data.payload);
        setTimeline((prev) =>
          prev.map((n) =>
            n.id === "plan_approval"
              ? { ...n, status: "paused", detail: "Awaiting your peer confirmation" }
              : n
          )
        );
        return;
      }

      if (evt.event === "node_completed") {
        const { node, summary } = evt.data;
        const detail = formatNodeDetail(node, summary);

        if (node === "fact_checker" && summary.passed === false && !summary.warnings_count) {
          const sides = summary.failing_sides?.join(" & ") || "debate";
          setRetryEvents((prev) => [
            ...prev,
            `Retry #${summary.retry_count ?? prev.length + 1}: re-running ${sides} (${summary.issues_count ?? 1} issue(s) flagged)`,
          ]);
        }

        setTimeline((prev) => {
          const next = prev.map((n) =>
            n.id === node ? { ...n, status: "completed" as const, detail } : n
          );

          if (node === "planner") {
            return next.map((n) =>
              n.id === "plan_approval" && n.status === "pending"
                ? { ...n, status: "running" as const }
                : n
            );
          }
          if (node === "plan_approval" && !summary.cancelled) {
            return next.map((n) =>
              STAGE2_IDS.includes(n.id) ? { ...n, status: "running" as const } : n
            );
          }
          if (STAGE2_IDS.includes(node)) {
            const allStage2Done = next
              .filter((n) => STAGE2_IDS.includes(n.id))
              .every((n) => n.status === "completed");
            if (allStage2Done) {
              return next.map((n) =>
                STAGE3_IDS.includes(n.id) ? { ...n, status: "running" as const } : n
              );
            }
          }
          if (STAGE3_IDS.includes(node)) {
            const allStage3Done = next
              .filter((n) => STAGE3_IDS.includes(n.id))
              .every((n) => n.status === "completed");
            if (allStage3Done) {
              return next.map((n) =>
                n.id === "fact_checker" ? { ...n, status: "running" as const } : n
              );
            }
          }
          if (node === "fact_checker") {
            if (summary.passed || summary.warnings_count) {
              return next.map((n) =>
                n.id === "synthesizer" ? { ...n, status: "running" as const } : n
              );
            }
            const failing = summary.failing_sides ?? [];
            return next.map((n) =>
              failing.includes(n.id as "bull" | "bear")
                ? { ...n, status: "retrying" as const, detail: "Revising flagged claims..." }
                : n
            );
          }
          return next;
        });
        return;
      }

      if (evt.event === "cancelled") {
        setHitlPayload(null);
        setView("home");
        setStatusNotice(evt.data.message);
        return;
      }

      if (evt.event === "report_ready") {
        setActiveReport(evt.data.report);
        setView("report");
        setHitlPayload(null);
        void loadSidebarData();
        return;
      }

      if (evt.event === "error") {
        setErrorMsg(evt.data.message);
        setHitlPayload(null);
      }
    },
    [loadSidebarData]
  );

  const handleStart = async (e: FormEvent) => {
    e.preventDefault();
    const cleaned = tickerInput.trim().toUpperCase();
    if (!cleaned) return;

    setErrorMsg(null);
    setStatusNotice(null);
    setActiveReport(null);
    setHitlPayload(null);
    setRetryEvents([]);
    setActiveTicker(cleaned);
    setTimeline(createInitialTimeline());
    setView("running");

    try {
      await startResearchStream(
        {
          ticker: cleaned,
          custom_question: customQuestion.trim() || null,
          auto_approve: autoApprove,
        },
        handleSSEEvent
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to start research.");
      setView("home");
    }
  };

  const handleHitlDecision = async (decision: HITLPlanDecision) => {
    if (!threadId) return;
    setSubmittingHitl(true);
    setHitlPayload(null);
    setErrorMsg(null);
    try {
      await resumeResearchStream(threadId, decision, handleSSEEvent);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to resume research.");
    } finally {
      setSubmittingHitl(false);
    }
  };

  const handleSelectReport = async (id: string) => {
    setErrorMsg(null);
    setStatusNotice(null);
    try {
      const saved = await fetchReport(id);
      setActiveReport(saved);
      setView("report");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load saved report.");
    }
  };

  const handleNewResearch = () => {
    setErrorMsg(null);
    setStatusNotice(null);
    setHitlPayload(null);
    setActiveReport(null);
    setView("home");
  };

  return (
    <div className="flex min-h-screen bg-[#F7F6F2] text-stone-900">
      <Sidebar
        reports={reports}
        selectedReportId={view === "report" ? activeReport?.id ?? null : null}
        health={health}
        loadingReports={loadingReports}
        onSelectReport={handleSelectReport}
        onNewResearch={handleNewResearch}
        onRefreshReports={loadSidebarData}
      />

      <main
        className={`h-screen flex-1 overflow-y-auto px-6 py-8 md:px-10 ${
          view === "home" ? "bg-editorial-grid" : ""
        }`}
      >
        {errorMsg && (
          <div className="mx-auto mb-6 flex max-w-3xl items-center gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 shadow-2xs">
            <AlertCircle className="h-4.5 w-4.5 shrink-0 text-rose-600" />
            <span>{errorMsg}</span>
          </div>
        )}

        {statusNotice && view === "home" && (
          <div className="mx-auto mb-6 max-w-2xl rounded-xl border border-stone-200 bg-white px-4 py-3 text-sm text-stone-600 shadow-2xs">
            {statusNotice}
          </div>
        )}

        {/* View 1: Editorial Home / Launchpad */}
        {view === "home" && (
          <div className="mx-auto max-w-3xl pt-6 md:pt-12">
            <div className="text-center">
              <span className="inline-flex items-center gap-2 rounded-full border border-teal-200 bg-teal-50/90 px-3.5 py-1 text-[11px] font-semibold tracking-wide text-teal-800">
                <span className="h-1.5 w-1.5 rounded-full bg-teal-600" />
                Multi-Agent Equity Research Desk
              </span>
              <h1 className="font-serif-editorial mt-4 text-4xl font-semibold leading-[1.12] tracking-tight text-stone-950 md:text-5xl">
                Institutional-grade research,
                <br />
                <span className="italic text-teal-800">verified claim by claim.</span>
              </h1>
              <p className="mx-auto mt-3.5 max-w-xl text-sm leading-relaxed text-stone-500">
                Enter any public equity ticker to launch parallel fundamentals, news, and web
                research, an adversarial Bull vs. Bear debate, and automated citation verification.
              </p>
            </div>

            {/* Command-Bar Search Card */}
            <form
              onSubmit={handleStart}
              className="mt-8 rounded-2xl border border-stone-200/90 bg-white p-6 shadow-lg shadow-stone-900/5"
            >
              <div className="relative flex flex-col gap-3 sm:flex-row">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute left-4 top-1/2 h-4.5 w-4.5 -translate-y-1/2 text-stone-400" />
                  <input
                    id="ticker-input"
                    type="text"
                    value={tickerInput}
                    onChange={(e) => setTickerInput(e.target.value.toUpperCase())}
                    placeholder="Enter ticker symbol (e.g. NVDA, AAPL, MSFT)"
                    autoFocus
                    className="w-full rounded-xl border border-stone-200 bg-[#FAF9F6] py-3.5 pl-11 pr-4 font-mono text-sm font-semibold uppercase tracking-wide text-stone-900 placeholder:font-sans placeholder:font-normal placeholder:normal-case placeholder:tracking-normal placeholder:text-stone-400 focus:border-teal-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-teal-600/15"
                  />
                </div>
                <button
                  type="submit"
                  disabled={!tickerInput.trim()}
                  className="inline-flex items-center justify-center gap-2 rounded-xl bg-[#0F1419] px-6 py-3.5 text-sm font-semibold text-white shadow-sm transition hover:bg-teal-800 disabled:opacity-40"
                >
                  Run Deep Dive
                  <ArrowRight className="h-4 w-4" />
                </button>
              </div>

              {/* Featured Company Chips */}
              <div className="mt-3.5 flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-medium text-stone-400">Quick launch:</span>
                {FEATURED_COMPANIES.map(({ ticker, name }) => (
                  <button
                    key={ticker}
                    type="button"
                    onClick={() => setTickerInput(ticker)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition ${
                      tickerInput === ticker
                        ? "border-teal-600 bg-teal-50 text-teal-900"
                        : "border-stone-200 bg-stone-50/80 text-stone-700 hover:border-stone-300 hover:bg-stone-100"
                    }`}
                  >
                    <span className="font-mono font-bold">{ticker}</span>
                    <span className="text-stone-400">{name}</span>
                  </button>
                ))}
              </div>

              {/* Optional Custom Question & HITL Switch */}
              <div className="mt-5 grid gap-4 border-t border-stone-100 pt-5 sm:grid-cols-[1fr_auto] sm:items-end">
                <div>
                  <label
                    htmlFor="custom-question"
                    className="text-[11px] font-semibold uppercase tracking-[0.12em] text-stone-400"
                  >
                    Custom Research Focus (Optional)
                  </label>
                  <input
                    id="custom-question"
                    type="text"
                    value={customQuestion}
                    onChange={(e) => setCustomQuestion(e.target.value)}
                    placeholder="e.g. How sustainable are cloud margins if AI capex moderates?"
                    className="mt-1.5 w-full rounded-xl border border-stone-200 bg-[#FAF9F6] px-3.5 py-2 text-xs text-stone-900 placeholder-stone-400 focus:border-teal-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-teal-600/15"
                  />
                </div>

                <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-stone-200 bg-[#FAF9F6] px-3.5 py-2 text-xs font-medium text-stone-600 transition hover:bg-stone-100">
                  <input
                    type="checkbox"
                    checked={autoApprove}
                    onChange={(e) => setAutoApprove(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-stone-300 text-teal-700 focus:ring-teal-600"
                  />
                  Auto-approve peers
                </label>
              </div>
            </form>

            {/* 4-Pillar Architecture Strip */}
            <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {WORKFLOW_PILLARS.map(({ icon: Icon, title, desc }) => (
                <div
                  key={title}
                  className="rounded-xl border border-stone-200/80 bg-white/85 p-4 backdrop-blur-xs"
                >
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-stone-100 text-teal-800">
                    <Icon className="h-4 w-4" />
                  </div>
                  <div className="mt-3 text-xs font-semibold text-stone-900">{title}</div>
                  <p className="mt-1 text-[11px] leading-relaxed text-stone-500">{desc}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* View 2: Visual Multi-Stage Agent Pipeline */}
        {view === "running" && (
          <AgentTimeline ticker={activeTicker} nodes={timeline} retryEvents={retryEvents} />
        )}

        {/* View 3: Executive Research Memo Dashboard */}
        {view === "report" && activeReport && <ReportDashboard saved={activeReport} />}
      </main>

      {/* HITL Plan Approval Modal */}
      {hitlPayload && (
        <HitlPlanModal
          plan={hitlPayload.plan}
          message={hitlPayload.message}
          submitting={submittingHitl}
          onDecision={handleHitlDecision}
        />
      )}
    </div>
  );
}
