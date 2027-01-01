import type {
  HITLPlanDecision,
  HealthResponse,
  ReportSummary,
  SSEEvent,
  SavedReport,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";

async function consumeSSEStream(
  response: Response,
  onEvent: (evt: SSEEvent) => void
): Promise<void> {
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const errBody = await response.json();
      if (typeof errBody?.detail === "string") detail = errBody.detail;
    } catch {
      // keep fallback detail
    }
    throw new Error(detail);
  }

  const reader = response.body?.getReader();
  if (!reader) {
    throw new Error("Streaming response body is unavailable.");
  }

  const decoder = new TextDecoder();
  let buffer = "";

  const emitBlock = (rawBlock: string) => {
    const trimmed = rawBlock.trim();
    if (!trimmed) return;
    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of trimmed.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }

    if (dataLines.length === 0) return;
    const parsed = JSON.parse(dataLines.join("\n"));
    onEvent({ event: eventName, data: parsed } as SSEEvent);
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // SSE frames are separated by a blank line (\n\n or \r\n\r\n).
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() ?? "";
    for (const block of parts) {
      emitBlock(block);
    }
  }

  if (buffer.trim()) {
    emitBlock(buffer);
  }
}

export async function startResearchStream(
  params: { ticker: string; custom_question?: string | null; auto_approve?: boolean },
  onEvent: (evt: SSEEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/research/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
    signal,
  });
  await consumeSSEStream(res, onEvent);
}

export async function resumeResearchStream(
  threadId: string,
  decision: HITLPlanDecision,
  onEvent: (evt: SSEEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/research/${encodeURIComponent(threadId)}/resume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(decision),
    signal,
  });
  await consumeSSEStream(res, onEvent);
}

export async function fetchReports(): Promise<ReportSummary[]> {
  const res = await fetch(`${API_BASE}/api/reports`);
  if (!res.ok) throw new Error(`Failed to load reports (${res.status})`);
  return res.json();
}

export async function fetchReport(reportId: string): Promise<SavedReport> {
  const res = await fetch(`${API_BASE}/api/reports/${encodeURIComponent(reportId)}`);
  if (!res.ok) throw new Error(`Failed to load report (${res.status})`);
  return res.json();
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch(`${API_BASE}/api/health`);
  if (!res.ok) throw new Error(`Health check failed (${res.status})`);
  return res.json();
}

export function buildReportMarkdown(saved: SavedReport): string {
  const r = saved.final_report;
  const lines: string[] = [
    `# ${r.ticker} Equity Research Memo — ${r.verdict} (${r.confidence}% Confidence)`,
    "",
    `- **Generated:** ${new Date(r.generated_at).toLocaleString()}`,
    `- **Time Horizon:** ${r.time_horizon}`,
  ];

  if (r.verification_summary) {
    const v = r.verification_summary;
    lines.push(
      `- **Fact-Check Verification:** ${v.verified_claims}/${v.total_claims} claims (${Math.round(v.verification_rate * 100)}%)`
    );
  }
  if (saved.plan?.custom_question) {
    lines.push(`- **Custom Question:** ${saved.plan.custom_question}`);
  }

  lines.push("", "## Executive Summary", "", r.executive_summary, "");

  if (r.key_drivers.length > 0) {
    lines.push("## Key Drivers", "", ...r.key_drivers.map((d) => `- ${d}`), "");
  }
  if (r.key_risks.length > 0) {
    lines.push("## Key Risks", "", ...r.key_risks.map((k) => `- ${k}`), "");
  }

  for (const side of ["bull", "bear"] as const) {
    const arg = saved.debate_arguments[side];
    if (!arg) continue;
    lines.push(`## ${side === "bull" ? "Bull Case" : "Bear Case"}`, "", `**Thesis:** ${arg.thesis}`, "");
    for (const c of arg.claims) {
      lines.push(`- ${c.statement} _(${c.evidence_ids.join(", ")})_`);
    }
    lines.push("");
  }

  if (r.warnings.length > 0) {
    lines.push("## Warnings", "", ...r.warnings.map((w) => `- ${w}`), "");
  }

  const citedIds = new Set<string>(r.evidence_ids);
  for (const side of ["bull", "bear"] as const) {
    for (const c of saved.debate_arguments[side]?.claims ?? []) {
      for (const eid of c.evidence_ids) citedIds.add(eid);
    }
  }
  if (citedIds.size > 0) {
    lines.push("## Evidence Store Citations", "");
    for (const eid of citedIds) {
      const item = saved.evidence_store[eid];
      if (!item) continue;
      const urlPart = item.url ? ` ([Source](${item.url}))` : "";
      lines.push(`- **[${item.id}]** ${item.content}${urlPart}`);
    }
  }

  return lines.join("\n");
}
