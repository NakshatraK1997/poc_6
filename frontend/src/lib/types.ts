// Mirrors backend/app/models/schemas.py. Decimals travel as strings ("3000.00") and are never converted for arithmetic.
export type Decimal = string;

export const CASE_STATUSES = ["draft", "scoped", "modelled", "analysed", "in_review", "approved", "rejected", "archived"] as const;
export const CASE_MODES = ["independent", "integrated"] as const;
export const COST_TYPES = ["one_time", "recurring"] as const;
export const COST_METHODS = ["fixed", "volume_x_unit"] as const;
export const COST_CATEGORIES = [
  "licence", "infrastructure", "development", "integration", "data_preparation", "training",
  "change_management", "support_maintenance", "llm_usage", "personnel", "contingency", "other",
] as const;
export const FREQUENCIES = ["monthly", "quarterly", "annual"] as const;
export const BENEFIT_TYPES = ["time_saving", "cost_reduction", "error_reduction", "revenue_uplift", "risk_avoidance", "other"] as const;
export const CALC_METHODS = ["time_x_rate", "unit_saving", "fixed_monthly"] as const;
export const CONFIDENCES = ["low", "medium", "high"] as const;
export const EVIDENCE_TYPES = ["user_provided", "document_supported", "ai_inferred"] as const;
export const INPUT_CATEGORIES = ["company", "process", "volume", "current_cost", "scope", "other"] as const;
export const ASSUMPTION_CATEGORIES = ["scope", "volume", "cost", "benefit", "adoption", "technical", "organisational", "financial", "other"] as const;
export const LINKED_ENTITY_TYPES = ["cost_item", "benefit_item", "case_input", "scenario"] as const;
export const IMPACT_LEVELS = ["low", "medium", "high"] as const;

export type CaseStatus = (typeof CASE_STATUSES)[number];
export type CaseMode = (typeof CASE_MODES)[number];
export type ItemStatus = "proposed" | "accepted" | "rejected";
export type SourceType = "user" | "import" | "agent";

export interface SourceRef { type: string; id?: string; system?: string; path?: string; quote?: string; label?: string }

export interface BusinessCase {
  id: string; title: string; mode: CaseMode; status: CaseStatus; revision: number; currency: string; horizon_months: number;
  discount_rate_annual: Decimal | null; company_name: string | null; industry: string | null; use_case_title: string | null;
  use_case_description: string | null; scope_summary: string | null; out_of_scope: string | null;
  created_by: string | null; updated_by: string | null; created_at: string; updated_at: string;
  analysis_stale: boolean; open_issues: { errors: number; warnings: number } | null;
}
export interface CaseSummary { id: string; title: string; mode: CaseMode; status: CaseStatus; revision: number; currency: string; updated_at: string; headline: unknown | null }
export interface Counts { inputs: number; costs: number; benefits: number; assumptions: number }
export interface Adjustment { id: string; target_type: string; target_id: string | null; target_key: string | null; parameter: string; value: Decimal; rationale: string | null }
export interface Scenario { id: string; kind: "worst" | "expected" | "best" | "custom"; name: string; description: string | null; rationale: string | null; source_type: SourceType; status: ItemStatus; adjustments: Adjustment[]; agent_run_id?: string | null }
export type CaseDetail = BusinessCase & { counts: Counts; scenarios?: Scenario[] };

interface Provenance {
  id: string; case_id: string; source_type: SourceType; status: ItemStatus; import_item_id: string | null; agent_run_id: string | null;
  source_refs: SourceRef[]; user_edited: boolean; created_at: string; updated_at: string; revision: number | null;
}
export interface CaseInput extends Provenance {
  category: string; key: string; label: string; value_numeric: Decimal | null; value_text: string | null; unit: string | null; notes: string | null;
}
export interface CostItem extends Provenance {
  name: string; cost_type: (typeof COST_TYPES)[number]; cost_method: (typeof COST_METHODS)[number]; category: string;
  amount: Decimal | null; unit_cost: Decimal | null; unit_label: string | null; volume_per_month: Decimal | null; volume_input_key: string | null;
  quantity: Decimal | null; volume_ramp_months: number; frequency: string | null; start_month: number; end_month: number | null;
  annual_escalation_rate: Decimal; uncertainty_low_rate: Decimal | null; uncertainty_high_rate: Decimal | null;
  confidence: string | null; evidence_type: string | null; rationale: string | null;
}
export interface BenefitItem extends Provenance {
  name: string; benefit_type: string; calc_method: (typeof CALC_METHODS)[number]; volume_per_month: Decimal | null; volume_input_key: string | null;
  quantity_saved_per_unit: Decimal | null; value_per_unit: Decimal | null; fixed_monthly_amount: Decimal | null; realisation_rate: Decimal;
  ramp_months: number; start_month: number; end_month: number | null; include_in_roi: boolean;
  uncertainty_low_rate: Decimal | null; uncertainty_high_rate: Decimal | null; confidence: string | null; evidence_type: string | null; rationale: string | null;
}
export interface Assumption extends Provenance {
  statement: string; category: string | null; linked_entity_type: string | null; linked_entity_id: string | null; impact_level: string | null; validated: boolean;
}

export type Collection = "inputs" | "cost-items" | "benefit-items" | "assumptions" | "risks" | "scenarios";
export interface Page<T> { items: T[]; next_cursor: string | null }

export interface ValidationIssue { severity: string; code: string; path?: string; message: string }

// ------------------------------------------------------------------ POC 4 integration (Stage 4). Mirrors backend/app/services/import_service.py.
export interface Integration { key: string; configured: boolean; reachable: boolean }
export interface Poc4Document { document_id: string; filename: string; status: string | null; created_at: string | null; analysis_id: string | null }
export type ImportDecision = "pending" | "accepted" | "rejected";
export type ValidationStatus = "ok" | "warning" | "error";
export type ImportTarget = "case_input" | "benefit_item" | "assumption" | "risk" | "scenario_adjustment" | "context_only";
export interface ImportItem {
  id: string; import_id?: string; entity_type: string; source_entity_id: string | null; source_path: string | null; target_kind: ImportTarget | null;
  target_id?: string | null; original_value: Record<string, unknown>; mapped_value: Record<string, unknown>; current_value: Record<string, unknown>;
  user_edited: boolean; decision: ImportDecision; validation_status: ValidationStatus; validation_messages: string[]; is_ai_estimate: boolean;
}
export interface ImportWarning { code: string; message: string }
export interface Poc4Preview {
  source_system: "poc4"; analysis_id: string; document_id: string | null; source_version: string | null; source_stale: boolean;
  process: { title: string; summary: string | null }; items: ImportItem[]; warnings: ImportWarning[];
}
export interface PocImportSummary {
  id: string; case_id: string; source_system: string; source_ref: { analysis_id: string; document_id?: string | null }; source_version: string | null;
  source_stale: boolean; snapshot_hash: string; status: "previewed" | "imported" | "applied" | "superseded" | "failed";
  validation_report: { summary?: { ok: number; warning: number; error: number }; warnings?: ImportWarning[] }; created_at: string; applied_at: string | null; item_count?: number;
}
export interface PocImport extends PocImportSummary {
  items: ImportItem[]; counts: { items: number; accepted: number; rejected: number; pending: number; errors: number };
}
export interface ApplyResult {
  import_id: string; created: { case_inputs: number; benefit_items: number; assumptions: number; risks: number };
  skipped: { item_id: string; reason: string; message: string }[]; revision: number;
}

// ------------------------------------------------------------------ financial analysis (existing Stage 3 API) and reports
export interface AnnualSummary { year: number; months: number; costs: Decimal; benefits: Decimal; net: Decimal; cumulative: Decimal }
export interface ScenarioResultOut {
  id: string; kind: string; name: string; initial_investment: Decimal; total_recurring_costs: Decimal; total_costs: Decimal; total_benefits: Decimal;
  capacity_benefits: Decimal; net_benefit: Decimal; roi: Decimal | null; payback_months: Decimal | null; payback_status: string; npv: Decimal | null;
  annual_summary: AnnualSummary[];
  /** Backend-computed run-rate summary (last 12 months of the horizon); display only. */
  run_rate?: { basis: string; annual_operating_cost: Decimal; monthly_operating_cost: Decimal; annual_savings: Decimal };
}
export interface SensitivityOut {
  driver_label: string; parameter: string; net_benefit_low: Decimal; net_benefit_high: Decimal; rank: number | null;
}
export interface AnalysisOut {
  id: string; case_id: string; case_revision: number; engine_version: string; analysis_scope: string; stale: boolean;
  config: { currency: string; horizon_months: number; discount_rate_annual: Decimal | null };
  scenarios: ScenarioResultOut[]; sensitivity: SensitivityOut[]; warnings: { code: string; message: string; severity?: string }[]; created_at: string;
}

export type ReportStatus = "queued" | "generating" | "draft" | "final" | "superseded" | "failed";
export interface ReportCell { display: string; raw: string | null; ref: { type: string; id: string; field: string } }
export interface ReportTable { title: string; columns: string[]; rows: (string | ReportCell)[][] }
export interface ReportSection { key: string; title: string; paragraphs: string[]; bullets: string[]; tables: ReportTable[]; from_narrative: boolean }
export interface ReportContent { title: string; generated_at: string; report_version: number; sections: ReportSection[]; narrative: { verdict: string } | null }
export interface ReportOut {
  id: string; case_id: string; version_no: number; status: ReportStatus; stage: string | null; error: string | null; case_revision: number;
  analysis_id: string; formats_generated: string[]; started_at: string | null; finished_at: string | null; created_at: string; case_changed: boolean;
  content?: ReportContent;
}
export type ReportFormat = "md" | "json" | "pptx" | "xlsx" | "docx";
/** Formats a user can request (docx is only downloaded when an older report already contains it). */
export const REPORT_FORMATS = ["md", "json", "pptx", "xlsx"] as const; // the legacy report page; stage 5 also requests docx

// ------------------------------------------------------------------ AI pipeline and agent runs (backend/app/routers/agents.py)
export const AGENTS = ["scoper", "cost_modeller", "benefit_modeller", "risk_sensitivity", "output_builder"] as const;
export type AgentName = (typeof AGENTS)[number];
export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";
export type PipelineStatus = "queued" | "running" | "awaiting_review" | "succeeded" | "failed" | "cancelled";
export type Awaiting = "scope_review" | "item_review" | "risk_review";
export interface PipelineAgentStatus { agent: string; status: RunStatus; agent_run_id: string; started_at: string | null; finished_at: string | null; error: string | null }
export interface PipelineRun {
  id: string; case_id: string; status: PipelineStatus; awaiting: Awaiting | null; message: string | null; error: string | null;
  plan: string[]; position: number; agents_requested: string[] | null; options: Record<string, unknown>; agents: PipelineAgentStatus[];
  analysis_id: string | null; blocked_agents: unknown[]; warnings: unknown[]; case_revision_at_start: number | null;
  started_at: string | null; finished_at: string | null; created_at: string;
}
export interface AgentRun {
  id: string; case_id: string; pipeline_run_id: string | null; agent: AgentName; status: RunStatus; attempt_count: number; proposals_applied: boolean | number | null;
  provider: string | null; model: string | null; prompt_tokens: number | null; completion_tokens: number | null; case_revision: number | null;
  prompt_version: string | null; error: string | null; started_at: string | null; finished_at: string | null; created_at: string; input_hash: string | null;
  output?: Record<string, unknown> | null; input_snapshot?: unknown; raw_output?: unknown;
}
export interface ScoperOutput {
  use_case_statement?: string; scope_summary?: string; out_of_scope?: string[]; success_measures?: string[]; affected_processes?: string[];
  required_inputs?: { key: string; label: string; unit?: string | null; why_needed: string; status: string }[];
  assumptions?: { statement: string }[]; missing_information?: string[]; clarifying_questions?: string[];
}
export interface ApplyAgentResult { created: Record<string, number>; superseded: number; already_applied: boolean; revision: number }

// ------------------------------------------------------------------ risks, review status, libraries, calculator
export interface DriverRef { type: string; id: string }
export interface Risk extends Provenance {
  title: string; description: string | null; category: string | null; likelihood: string | null; impact: string | null;
  affected_driver_refs: DriverRef[]; mitigation: string | null; owner: string | null;
}
export interface ReviewStage { key: string; label: string; owner_role: string; state: string; detail: string }
export interface Authority {
  authentication: string; individual_identity_verified: boolean; approval_enabled: boolean; reason: string; required_to_enable: string[];
}
export interface ReviewStatus {
  case_id: string; case_status: string; revision: number; authority: Authority;
  pending: { cost_items: number; benefit_items: number; assumptions: number; risks: number; scenarios: number };
  stages: ReviewStage[]; can_generate_report: boolean; can_deliver_to_client: boolean; delivery_notice: string;
  approval: Approval | null;
}
/** An interim sign-off: the approver name is typed by the user and is never verified. */
export interface Approval { id: string; report_id: string; status: string; approver_name: string; comment: string | null; decided_at: string; identity_verified: false; note: string }

export const COST_LIBRARIES = ["dev_rate_card", "cloud_pricing", "llm_pricing", "support_maintenance"] as const;
export const BENEFIT_LIBRARIES = ["productivity_benchmark", "time_saving", "error_reduction", "revenue_improvement"] as const;
export type LibraryKey = (typeof COST_LIBRARIES)[number] | (typeof BENEFIT_LIBRARIES)[number];
export interface LibraryInfo { library: LibraryKey; agent: string; title: string; unit_hint: string; active: number; verified: number }
export interface ReferenceRow {
  id: string; library: LibraryKey; name: string; description: string | null; industry: string | null; region: string | null; unit: string; currency: string | null;
  value_low: Decimal; value_expected: Decimal; value_high: Decimal; attributes: Record<string, string | number | boolean | null>;
  source_name: string; source_url: string | null; source_reference: string | null; source_date: string | null; assumptions: string; confidence: string;
  verification_status: "unverified" | "verified"; verified_by: string | null; verified_at: string | null; active: boolean; agent: string;
  verified_by_is_unverified_actor: boolean; created_by: string | null; updated_by: string | null; created_at: string; updated_at: string;
}
export interface ReferenceFilters { library?: string; active?: boolean; verification_status?: string; q?: string }
export interface LlmUsageResult {
  currency: string | null; cost_per_request: Decimal; cost_per_1000_requests: Decimal; unit_cost_4dp: Decimal; estimated_monthly_cost: Decimal | null;
  price_sources: { type: string; id: string; label: string; verification_status: string }[]; warnings: string[]; note: string;
}
