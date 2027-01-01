import { useEffect, useState } from "react";
import {
  BarChart3,
  CheckCircle2,
  Clock,
  Globe,
  Loader2,
  Newspaper,
  PauseCircle,
  RotateCcw,
  Scale,
  ShieldCheck,
  Sparkles,
  TrendingDown,
  TrendingUp,
} from "lucide-react";

import type { NodeSummary } from "../types";

export type NodeRunState = "pending" | "running" | "paused" | "completed" | "retrying";

export interface TimelineNode {
  id: string;
  label: string;
  subtitle: string;
  stage: string;
  status: NodeRunState;
  detail?: string;
}

export function createInitialTimeline(): TimelineNode[] {
  return [
    { id: "planner", label: "Research Planner", subtitle: "Finnhub peers & focus agenda", stage: "Stage 1", status: "running" },
    { id: "plan_approval", label: "HITL Plan Gate", subtitle: "Human peer & scope sign-off", stage: "Stage 1", status: "pending" },
    { id: "fundamentals", label: "Fundamentals & Peers", subtitle: "yfinance metrics + medians", stage: "Stage 2", status: "pending" },
    { id: "news", label: "News & Sentiment", subtitle: "30-day Finnhub headlines", stage: "Stage 2", status: "pending" },
    { id: "web_research", label: "Web Research", subtitle: "Bounded Tavily ReAct loop", stage: "Stage 2", status: "pending" },
    { id: "bull", label: "Bull Analyst", subtitle: "Evidence-backed upside thesis", stage: "Stage 3", status: "pending" },
    { id: "bear", label: "Bear Analyst", subtitle: "Evidence-backed downside risks", stage: "Stage 3", status: "pending" },
    { id: "fact_checker", label: "Two-Layer Fact-Checker", subtitle: "Python ID gate + LLM grounding judge", stage: "Stage 4", status: "pending" },
    { id: "synthesizer", label: "Senior Investment Advisor", subtitle: "Final verdict & conviction memo", stage: "Stage 5", status: "pending" },
  ];
}

export function formatNodeDetail(node: string, summary: NodeSummary): string {
  if (node === "planner") {
    const peers = summary.peers?.length ? summary.peers.join(", ") : "standalone";
    return `Peers: ${peers}`;
  }
  if (node === "plan_approval") {
    return summary.cancelled ? "Cancelled by user" : "Scope approved";
  }
  if (node === "fundamentals" || node === "news" || node === "web_research") {
    const degraded = summary.degraded_count ? ` · ${summary.degraded_count} degraded` : "";
    return `${summary.evidence_count ?? 0} sources logged${degraded}`;
  }
  if (node === "bull" || node === "bear") {
    return `${summary.claims_count ?? 0} cited claims`;
  }
  if (node === "fact_checker") {
    const pct =
      summary.verification_rate !== undefined
        ? `${Math.round(summary.verification_rate * 100)}% verified`
        : "";
    if (summary.passed) return `Passed · ${pct}`;
    if (summary.warnings_count) {
      return `Max retries hit · unverified claims dropped (${pct})`;
    }
    const sides = summary.failing_sides?.join(" & ") || "debate";
    return `Retry #${summary.retry_count ?? 1}: revising ${sides} (${pct})`;
  }
  if (node === "synthesizer") {
    return `${summary.verdict ?? "Complete"} · ${summary.confidence ?? 0}% conviction`;
  }
  return "";
}

const NODE_ICONS: Record<string, typeof BarChart3> = {
  planner: Sparkles,
  plan_approval: PauseCircle,
  fundamentals: BarChart3,
  news: Newspaper,
  web_research: Globe,
  bull: TrendingUp,
  bear: TrendingDown,
  fact_checker: ShieldCheck,
  synthesizer: Scale,
};

function StatusDot({ status }: { status: NodeRunState }) {
  if (status === "completed") {
    return <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />;
  }
  if (status === "running") {
    return <Loader2 className="h-4 w-4 shrink-0 animate-spin text-teal-600" />;
  }
  if (status === "retrying") {
    return <RotateCcw className="h-4 w-4 shrink-0 animate-spin text-amber-600" />;
  }
  if (status === "paused") {
    return <PauseCircle className="h-4 w-4 shrink-0 text-sky-600" />;
  }
  return <span className="h-2.5 w-2.5 shrink-0 rounded-full border border-stone-300 bg-stone-100" />;
}

function NodeCard({
  node,
  accent,
}: {
  node: TimelineNode;
  accent?: "bull" | "bear";
}) {
  const Icon = NODE_ICONS[node.id] ?? Sparkles;

  const stateClasses =
    node.status === "running"
      ? "border-teal-500/60 bg-white shadow-md ring-2 ring-teal-500/15"
      : node.status === "retrying"
      ? "border-amber-400 bg-amber-50/60 shadow-sm ring-2 ring-amber-400/20"
      : node.status === "paused"
      ? "border-sky-400 bg-sky-50/50 shadow-sm"
      : node.status === "completed"
      ? accent === "bull"
        ? "border-emerald-200 bg-emerald-50/30"
        : accent === "bear"
        ? "border-rose-200 bg-rose-50/30"
        : "border-stone-200 bg-white"
      : "border-stone-200/70 bg-stone-50/60 opacity-60";

  return (
    <div className={`rounded-xl border p-4 transition-all duration-300 ${stateClasses}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div
            className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
              node.status === "completed"
                ? accent === "bull"
                  ? "bg-emerald-100 text-emerald-700"
                  : accent === "bear"
                  ? "bg-rose-100 text-rose-700"
                  : "bg-teal-50 text-teal-700"
                : node.status === "running"
                ? "bg-teal-600 text-white"
                : node.status === "retrying"
                ? "bg-amber-100 text-amber-700"
                : "bg-stone-100 text-stone-500"
            }`}
          >
            <Icon className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-xs font-semibold text-stone-900">{node.label}</div>
            <div className="truncate text-[11px] text-stone-500">{node.subtitle}</div>
          </div>
        </div>
        <StatusDot status={node.status} />
      </div>
      {node.detail && (
        <div className="mt-2.5 border-t border-stone-200/60 pt-2 font-mono text-[11px] text-stone-600">
          {node.detail}
        </div>
      )}
    </div>
  );
}

interface AgentTimelineProps {
  ticker: string;
  nodes: TimelineNode[];
  retryEvents: string[];
}

export function AgentTimeline({ ticker, nodes, retryEvents }: AgentTimelineProps) {
  const [elapsedSec, setElapsedSec] = useState(0);

  useEffect(() => {
    const start = Date.now();
    const timer = window.setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - start) / 1000));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [ticker]);

  const byId = Object.fromEntries(nodes.map((n) => [n.id, n])) as Record<string, TimelineNode>;
  const completedCount = nodes.filter((n) => n.status === "completed").length;
  const pct = Math.round((completedCount / nodes.length) * 100);
  const mins = String(Math.floor(elapsedSec / 60)).padStart(2, "0");
  const secs = String(elapsedSec % 60).padStart(2, "0");

  return (
    <div className="mx-auto max-w-4xl space-y-6 pb-10">
      {/* Header Bar */}
      <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-teal-700">
              Live Multi-Agent Execution
            </div>
            <h2 className="font-serif-editorial mt-1 text-3xl font-semibold tracking-tight text-stone-900">
              Preparing Research Memo for{" "}
              <span className="font-mono text-2xl text-teal-700">{ticker}</span>
            </h2>
          </div>

          <div className="flex items-center gap-3">
            {retryEvents.length > 0 && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-800">
                <RotateCcw className="h-3.5 w-3.5" />
                {retryEvents.length} Targeted {retryEvents.length === 1 ? "Retry" : "Retries"}
              </span>
            )}
            <div className="inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-stone-50 px-3 py-1 font-mono text-xs font-medium tabular-nums text-stone-600">
              <Clock className="h-3.5 w-3.5 text-stone-400" />
              {mins}:{secs}
            </div>
          </div>
        </div>

        {/* Thin Progress Bar */}
        <div className="mt-5">
          <div className="mb-1.5 flex items-center justify-between text-[11px] text-stone-500">
            <span>Pipeline Progress</span>
            <span className="font-mono font-semibold tabular-nums text-stone-700">
              {completedCount}/{nodes.length} steps ({pct}%)
            </span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-stone-100">
            <div
              className="h-full rounded-full bg-teal-600 transition-all duration-500"
              style={{ width: `${Math.max(pct, 6)}%` }}
            />
          </div>
        </div>
      </div>

      {/* Stage 1: Planning & HITL */}
      <section className="space-y-2.5">
        <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
          Stage 1 · Scope &amp; Peer Selection
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <NodeCard node={byId.planner} />
          <NodeCard node={byId.plan_approval} />
        </div>
      </section>

      {/* Stage 2: Parallel Specialists */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
            Stage 2 · Parallel Data &amp; Research Specialists
          </span>
          <span className="rounded-full bg-stone-200/70 px-2 py-0.5 text-[10px] font-medium text-stone-600">
            3 Concurrent Branches
          </span>
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          <NodeCard node={byId.fundamentals} />
          <NodeCard node={byId.news} />
          <NodeCard node={byId.web_research} />
        </div>
      </section>

      {/* Stage 3: Adversarial Debate */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
            Stage 3 · Adversarial Investment Debate
          </span>
          <span className="rounded-full bg-stone-200/70 px-2 py-0.5 text-[10px] font-medium text-stone-600">
            Bull vs. Bear
          </span>
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <NodeCard node={byId.bull} accent="bull" />
          <NodeCard node={byId.bear} accent="bear" />
        </div>
      </section>

      {/* Stages 4 & 5: Fact-Checker & Senior Advisor */}
      <section className="space-y-2.5">
        <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-400">
          Stages 4 &amp; 5 · Verification Gate &amp; Investment Verdict
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <NodeCard node={byId.fact_checker} />
          <NodeCard node={byId.synthesizer} />
        </div>
      </section>

      {/* Retry Audit Trail */}
      {retryEvents.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-900">
          <div className="mb-1.5 font-semibold text-amber-800">
            Fact-Checker Targeted Retry Log
          </div>
          <ul className="space-y-1">
            {retryEvents.map((msg, i) => (
              <li key={i} className="font-mono text-[11px]">
                → {msg}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
