import { useEffect } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Lock } from "lucide-react";
import { Badge, Button, EmptyState, ErrorState, LoadingBlock, StatusBadge } from "../components/ui";
import { StageStepper } from "../components/StageStepper";
import { useAnalysis, useCase, useImports, useInputs, usePipelines, useReports, useReviewStatus } from "../lib/queries";
import { setSelectedCaseId } from "../lib/settings";
import { buildStages, isStageKey, reachableCount, STAGES, type StageKey } from "../lib/stages";
import { label } from "../lib/format";
import { StageInput } from "./stages/StageInput";
import { StageReview } from "./stages/StageReview";
import { StageAnalysis } from "./stages/StageAnalysis";
import { StageFinancials } from "./stages/StageFinancials";
import { StageReport } from "./stages/StageReport";

/** One business case, five stages. The stage is part of the URL (/cases/:id/:stage) so a refresh or a shared link lands in the same place. */
export function CaseWorkflow() {
  const { id, stage } = useParams();
  const nav = useNavigate();
  const q = useCase(id);
  const inputs = useInputs(id);
  const imports = useImports(id);
  const pipelines = usePipelines(id);
  const review = useReviewStatus(id);
  const analysis = useAnalysis(id);
  const reports = useReports(id);
  useEffect(() => { if (id) setSelectedCaseId(id); }, [id]); // lets old bookmarks (/pipeline, /reports, …) find the open case

  if (q.isLoading) return <LoadingBlock text="Loading business case…" />;
  if (q.isError) {
    if ((q.error as { status?: number }).status === 404) return <EmptyState title="Business case not found" action={<Link to="/cases"><Button>Back to business cases</Button></Link>} />;
    return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the business case" />;
  }
  const c = q.data!;
  const stages = buildStages({ c, inputs: inputs.data, imports: imports.data?.items, pipelines: pipelines.data?.items, review: review.data, analysis: analysis.data, reports: reports.data?.items });
  const reach = reachableCount(stages);
  const current = stages.findIndex((s) => s.status === "current");

  if (!isStageKey(stage)) return <Navigate to={`/cases/${c.id}/${STAGES[Math.max(current, 0)].key}`} replace />;
  const index = STAGES.findIndex((s) => s.key === stage);
  const go = (to: StageKey) => nav(`/cases/${c.id}/${to}`);
  const next = () => go(STAGES[Math.min(index + 1, STAGES.length - 1)].key);
  const readOnly = c.status === "archived" || c.status === "in_review" || c.status === "approved";

  const body: Record<StageKey, React.ReactNode> = {
    input: <StageInput c={c} readOnly={readOnly} onNext={next} />,
    review: <StageReview c={c} readOnly={readOnly} onNext={next} />,
    analysis: <StageAnalysis c={c} readOnly={readOnly} onNext={next} />,
    financials: <StageFinancials c={c} readOnly={readOnly} onNext={next} />,
    report: <StageReport c={c} readOnly={readOnly} />,
  };
  return (
    <div>
      <Link to="/cases" className="mb-3 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-700"><ArrowLeft className="h-4 w-4" />Business cases</Link>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{c.title}</h1>
        <StatusBadge status={c.status} />
        {c.status !== "approved" && <Badge tone="amber">DRAFT</Badge>}
        <Link to={`/cases/${c.id}/details`} className="ml-auto text-sm text-slate-500 hover:text-slate-700 hover:underline">Case details</Link>
      </div>
      {readOnly && <p role="status" className="mb-4 flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-100 px-4 py-2.5 text-sm text-slate-700"><Lock className="h-4 w-4" aria-hidden />This case is {label(c.status).toLowerCase()} and cannot be edited.</p>}
      <StageStepper caseId={c.id} stages={stages} active={stage} reach={reach} />
      <section aria-label={STAGES[index].label}>
        <h2 className="mb-4 text-lg font-semibold text-slate-900">{index + 1}. {STAGES[index].label}</h2>
        {body[stage]}
      </section>
    </div>
  );
}
