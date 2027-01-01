/** TypeScript mirrors of Capital Compass v2 Pydantic schemas & SSE events. */

export type DebateSide = "bull" | "bear";

export interface EvidenceItem {
  id: string;
  source_type: "fundamentals" | "peers" | "news" | "web";
  ticker: string;
  title: string;
  content: string;
  metric_key?: string | null;
  url?: string | null;
  published_at?: string | null;
  fetched_at: string;
}

export interface SourceStatus {
  source: "yfinance" | "finnhub_peers" | "finnhub_news" | "tavily";
  ticker: string;
  status: "ok" | "degraded" | "failed";
  error_message?: string | null;
}

export interface ResearchPlan {
  ticker: string;
  peers: string[];
  focus_areas: string[];
  custom_question?: string | null;
}

export interface HITLPlanDecision {
  action: "approve" | "edit" | "cancel";
  peers?: string[] | null;
  custom_question?: string | null;
}

export interface PricePoint {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface FundamentalsMetrics {
  ticker: string;
  company_name?: string | null;
  sector?: string | null;
  industry?: string | null;
  currency: string;
  current_price?: number | null;
  market_cap?: number | null;
  pe_ratio?: number | null;
  forward_pe?: number | null;
  revenue_growth_yoy?: number | null;
  gross_margin?: number | null;
  operating_margin?: number | null;
  return_on_equity?: number | null;
  debt_to_equity?: number | null;
  free_cash_flow?: number | null;
}

export interface FundamentalsData {
  ticker: string;
  metrics: FundamentalsMetrics;
  peers: FundamentalsMetrics[];
  peer_medians: Record<string, number>;
  price_history_1y: PricePoint[];
  fetched_at: string;
}

export interface Claim {
  statement: string;
  evidence_ids: string[];
}

export interface DebateArgument {
  side: DebateSide;
  ticker: string;
  thesis: string;
  claims: Claim[];
  caveats: string[];
}

export interface VerificationIssue {
  side: DebateSide;
  claim_index: number;
  layer: "layer1_id" | "layer2_llm";
  severity: "error" | "warning";
  message: string;
  evidence_id?: string | null;
}

export interface VerificationReport {
  passed: boolean;
  total_claims: number;
  verified_claims: number;
  verification_rate: number;
  failing_sides: DebateSide[];
  issues: VerificationIssue[];
}

export interface FinalReport {
  ticker: string;
  verdict: "Invest" | "Hold" | "Avoid";
  confidence: number;
  time_horizon: string;
  executive_summary: string;
  key_drivers: string[];
  bull_summary: string;
  bear_summary: string;
  key_risks: string[];
  evidence_ids: string[];
  degraded_sources: SourceStatus[];
  warnings: string[];
  verification_summary?: VerificationReport | null;
  generated_at: string;
}

export interface ReportSummary {
  id: string;
  thread_id: string;
  ticker: string;
  verdict: "Invest" | "Hold" | "Avoid";
  confidence: number;
  created_at: string;
}

export interface SavedReport {
  id: string;
  thread_id: string;
  ticker: string;
  created_at: string;
  plan?: ResearchPlan | null;
  final_report: FinalReport;
  fundamentals_data?: FundamentalsData | null;
  debate_arguments: Partial<Record<DebateSide, DebateArgument>>;
  evidence_store: Record<string, EvidenceItem>;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  postgres: boolean;
  redis: boolean;
  tensorzero: boolean;
}

export interface HitlInterruptPayload {
  type: string;
  message: string;
  plan: ResearchPlan;
}

export interface NodeSummary {
  peers?: string[];
  focus_areas?: string[];
  cancelled?: boolean;
  evidence_count?: number;
  degraded_count?: number;
  claims_count?: number;
  passed?: boolean;
  retry_count?: number | null;
  failing_sides?: DebateSide[];
  verification_rate?: number;
  issues_count?: number;
  warnings_count?: number;
  verdict?: string;
  confidence?: number;
}

export type SSEEvent =
  | { event: "run_started"; data: { thread_id: string; ticker: string } }
  | { event: "node_completed"; data: { thread_id: string; node: string; summary: NodeSummary } }
  | { event: "hitl_interrupt"; data: { thread_id: string; payload: HitlInterruptPayload } }
  | { event: "cancelled"; data: { thread_id: string; message: string } }
  | { event: "report_ready"; data: { thread_id: string; report_id: string; report: SavedReport } }
  | { event: "error"; data: { thread_id: string; message: string } };
