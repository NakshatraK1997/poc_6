import type { AnalysisOut, CaseDetail, CaseInput, PipelineRun, PocImportSummary, ReportOut, ReviewStatus } from "./types";

/** The five stages of a business case, in order. */
export const STAGES = [
  { key: "input", label: "Upload / Enter use case" },
  { key: "review", label: "Extract & review" },
  { key: "analysis", label: "AI analysis" },
  { key: "financials", label: "Financial analysis" },
  { key: "report", label: "Business case report" },
] as const;
export type StageKey = (typeof STAGES)[number]["key"];
export const isStageKey = (v: string | undefined): v is StageKey => STAGES.some((s) => s.key === v);

/** Narrative fields collected from the document (or typed by the user). Keys match the backend's `extract_<key>` inputs. */
export const NARRATIVE_FIELDS = [
  { key: "business_problem", label: "Business problem", required: true, hint: "What problem is the organisation trying to solve?" },
  { key: "current_process", label: "Current process", required: false, hint: "How is the work done today?" },
  { key: "challenges", label: "Challenges", required: false, hint: "What goes wrong or costs time and money today?" },
  { key: "proposed_solution", label: "Proposed AI solution", required: true, hint: "What would the AI do?" },
  { key: "expected_improvements", label: "Expected improvements", required: false, hint: "What should get better, and by how much (as stated)?" },
  { key: "available_metrics", label: "Available metrics", required: false, hint: "Volumes, times, costs or error rates you can point to." },
] as const;
export type NarrativeKey = (typeof NARRATIVE_FIELDS)[number]["key"];

const live = (i: CaseInput) => i.status !== "rejected";
export const documentsOf = (inputs: CaseInput[]) => inputs.filter((i) => /^document_\d+$/.test(i.key) && live(i));

export function narrativeOf(inputs: CaseInput[]): Partial<Record<NarrativeKey, CaseInput>> {
  const out: Partial<Record<NarrativeKey, CaseInput>> = {};
  for (const f of NARRATIVE_FIELDS) out[f.key] = inputs.find((i) => i.key === `extract_${f.key}` && live(i));
  return out;
}

/** Confirmed = at least one field is accepted and none is still waiting for the user. */
export function narrativeState(inputs: CaseInput[]) {
  const rows = Object.values(narrativeOf(inputs)).filter((r): r is CaseInput => !!r);
  const pending = rows.filter((r) => r.status === "proposed").length;
  const accepted = rows.filter((r) => r.status === "accepted").length;
  const required = NARRATIVE_FIELDS.filter((f) => f.required).every((f) => narrativeOf(inputs)[f.key]?.status === "accepted");
  return { pending, accepted, confirmed: pending === 0 && accepted > 0 && required };
}

export type StageStatus = "done" | "current" | "pending";
export interface StageInfo { key: StageKey; label: string; status: StageStatus; detail: string }
export interface StageData {
  c?: CaseDetail; inputs?: CaseInput[]; imports?: PocImportSummary[]; pipelines?: PipelineRun[];
  review?: ReviewStatus; analysis?: AnalysisOut | null; reports?: ReportOut[];
}

/** Derives the five stage states from data the app already loads. Nothing here calculates a figure. */
export function buildStages({ c, inputs = [], imports = [], pipelines = [], review, analysis, reports = [] }: StageData): StageInfo[] {
  const docs = documentsOf(inputs);
  const narrative = narrativeState(inputs);
  const pend = review?.pending;
  const itemsPending = pend ? pend.cost_items + pend.benefit_items + pend.assumptions + pend.risks + pend.scenarios : 0;
  const latest = pipelines[0];
  const hasInput = docs.length > 0 || narrative.accepted + narrative.pending > 0 || imports.length > 0 || !!c?.use_case_description;
  const aiRan = latest?.status === "succeeded" || (latest?.status === "awaiting_review") || !!analysis || (c?.counts.costs ?? 0) + (c?.counts.benefits ?? 0) > 0;
  const aiDone = aiRan && itemsPending === 0 && latest?.status !== "running" && latest?.status !== "queued" && latest?.status !== "awaiting_review";
  const fresh = !!analysis && !analysis.stale && analysis.analysis_scope === "combined";
  const ready = reports.some((r) => r.status === "draft" || r.status === "final");

  const done: [StageKey, boolean, string, string][] = [
    ["input", hasInput, "Source recorded", "Upload a document, enter a use case or import from POC 4"],
    ["review", narrative.confirmed, "Information confirmed", narrative.pending > 0 ? `${narrative.pending} extracted field(s) need your confirmation` : "Review and confirm the extracted information"],
    ["analysis", aiDone, "Proposals reviewed", itemsPending > 0 ? `${itemsPending} proposal(s) need a decision` : "Run the AI analysis"],
    ["financials", fresh, "Results are current", analysis?.stale ? "Re-run the financial analysis" : "Run the financial analysis"],
    ["report", ready, "Draft report ready", "Generate the business case report"],
  ];
  let currentSet = false;
  return STAGES.map((s, i) => {
    const [, isDone, doneText, todoText] = done[i];
    let status: StageStatus = "pending";
    if (isDone) status = "done";
    else if (!currentSet) { status = "current"; currentSet = true; }
    return { key: s.key, label: s.label, status, detail: isDone ? doneText : todoText };
  });
}

/** Index of the furthest stage a user may open: every stage up to and including the current one. */
export const reachableCount = (stages: StageInfo[]) => {
  const cur = stages.findIndex((s) => s.status === "current");
  return cur === -1 ? stages.length : cur + 1;
};
