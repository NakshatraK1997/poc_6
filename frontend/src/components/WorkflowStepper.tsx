import { Link } from "react-router-dom";
import clsx from "clsx";
import { Check, Lock } from "lucide-react";
import { useAnalysis, useCase, usePipelines, useReports, useReviewStatus } from "../lib/queries";
import type { AnalysisOut, CaseDetail, PipelineRun, ReportOut, ReviewStatus } from "../lib/types";
import { label } from "../lib/format";
import { Badge } from "./ui";

export type StepStatus = "done" | "current" | "pending" | "blocked";
export interface StepInfo { key: string; label: string; to: string; status: StepStatus; detail: string }
export interface StepInput { c?: CaseDetail; review?: ReviewStatus; analysis?: AnalysisOut | null; pipelines?: PipelineRun[]; reports?: ReportOut[] }

const READY = ["draft", "final"];

/** Pure derivation of the seven workflow steps from data the app already loads. Nothing here calculates a figure. */
export function buildSteps({ c, review, analysis, pipelines, reports }: StepInput): StepInfo[] {
  const pend = review?.pending;
  const itemsPending = pend ? pend.cost_items + pend.benefit_items + pend.assumptions : 0;
  const riskPending = pend ? pend.risks + pend.scenarios : 0;
  const latest = pipelines?.[0];
  const caseReady = !!c?.scope_summary || (c?.counts.inputs ?? 0) > 0;
  const modelled = (c?.counts.costs ?? 0) + (c?.counts.benefits ?? 0) > 0;
  const itemStageDone = review?.stages.find((s) => s.key === "item_review")?.state === "done";
  const fresh = !!analysis && !analysis.stale;
  const readyReport = reports?.find((r) => READY.includes(r.status));
  const exportReady = (readyReport?.formats_generated ?? []).some((f) => f === "pptx" || f === "xlsx");

  let ai: [StepStatus, string];
  if (latest && ["queued", "running", "awaiting_review"].includes(latest.status)) ai = ["current", latest.status === "awaiting_review" ? "Waiting for your review" : "Pipeline is running"];
  else if (latest?.status === "failed") ai = ["blocked", "The last pipeline run failed; open it to retry"];
  else if (latest?.status === "succeeded") ai = ["done", "The last pipeline run finished"];
  else if (modelled) ai = ["done", "Costs and benefits are in the model"];
  else ai = caseReady ? ["current", "Start the AI pipeline"] : ["pending", "Not started"];

  let items: [StepStatus, string];
  if (itemsPending > 0) items = ["current", `${itemsPending} proposal(s) need a decision`];
  else items = itemStageDone ? ["done", "Proposals reviewed"] : ["pending", "No accepted items yet"];

  let fin: [StepStatus, string];
  if (analysis) fin = analysis.stale ? ["current", "Analysis is stale: re-run it"] : ["done", "Analysis is current"];
  else fin = itemStageDone ? ["current", "Run the financial analysis"] : ["pending", "Needs accepted costs and benefits"];

  let scen: [StepStatus, string];
  if (riskPending > 0) scen = ["current", `${riskPending} risk/scenario proposal(s) need a decision`];
  else scen = fresh ? ["done", "Scenarios and risks reviewed"] : ["pending", "Needs a current analysis"];

  let rep: [StepStatus, string];
  if (readyReport) rep = ["done", `Report v${readyReport.version_no} is ${label(readyReport.status).toLowerCase()}`];
  else if (review?.can_generate_report) rep = ["current", "Ready to generate"];
  else rep = analysis ? ["blocked", "Resolve pending proposals and keep the analysis current"] : ["pending", "Needs a current analysis"];

  const exp: [StepStatus, string] = exportReady ? ["done", "PowerPoint/Excel files are ready (draft for internal review)"]
    : readyReport ? ["current", "Request PowerPoint or Excel in a new report"] : ["pending", "Needs a report"];

  const out = (key: string, text: string, to: string, [status, detail]: [StepStatus, string]): StepInfo => ({ key, label: text, to, status, detail });
  return [
    out("case", "Business Case", c ? `/cases/${c.id}` : "/cases", caseReady ? ["done", "Case details and scope recorded"] : ["current", "Record the scope and inputs"]),
    out("analysis", "AI Analysis", "/pipeline", ai),
    out("review", "Proposal Review", "/review", items),
    out("financial", "Financial Analysis", "/analysis", fin),
    out("scenarios", "Scenario Review", "/scenarios", scen),
    out("report", "Report Generation", "/reports", rep),
    out("export", "PowerPoint / Excel download", "/reports", exp),
  ];
}

const tone = { done: "green", current: "blue", pending: "slate", blocked: "red" } as const;

export function StepperView({ steps }: { steps: StepInfo[] }) {
  return (
    <nav aria-label="Workflow" className="mb-6 rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
      <ol className="grid gap-2 sm:grid-cols-2 lg:grid-cols-7">
        {steps.map((s, i) => (
          <li key={s.key} data-status={s.status} className={clsx("rounded-lg border px-3 py-2", s.status === "current" ? "border-brand-500 bg-brand-50/50" : "border-slate-100")}>
            <Link to={s.to} aria-current={s.status === "current" ? "step" : undefined} title={s.detail} className="flex items-center gap-1.5 text-sm font-medium text-slate-900 hover:underline">
              {s.status === "done" ? <Check className="h-4 w-4 text-emerald-600" aria-hidden /> : s.status === "blocked" ? <Lock className="h-4 w-4 text-red-600" aria-hidden /> : null}
              <span>{i + 1}. {s.label}</span>
            </Link>
            <p className="mt-1"><Badge tone={tone[s.status]}>{label(s.status)}</Badge></p>
            <p className="mt-1 text-xs text-slate-500">{s.detail}</p>
          </li>
        ))}
      </ol>
    </nav>
  );
}

/** The seven-step workflow for one case, shown at the top of the case and workflow pages. */
export function WorkflowStepper({ caseId }: { caseId: string }) {
  const c = useCase(caseId);
  const review = useReviewStatus(caseId);
  const analysis = useAnalysis(caseId);
  const pipelines = usePipelines(caseId);
  const reports = useReports(caseId);
  if (c.isError) return <p role="status" className="mb-6 text-sm text-slate-500">Workflow status is unavailable right now.</p>;
  if (c.isLoading) return <p role="status" className="mb-6 text-sm text-slate-500">Loading workflow status…</p>;
  return <StepperView steps={buildSteps({ c: c.data, review: review.data, analysis: analysis.data, pipelines: pipelines.data?.items, reports: reports.data?.items })} />;
}
