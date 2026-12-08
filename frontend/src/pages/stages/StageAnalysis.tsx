import { useState } from "react";
import { Bot, Play } from "lucide-react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { Button, Card, ErrorState, LoadingBlock, MutationError } from "../../components/ui";
import { agentLabel, Monitor } from "../Pipeline";
import { ProposalReviewBody } from "../ProposalReview";
import { Risks, Scenarios } from "../ScenarioReview";
import { AssumptionsBody } from "../Assumptions";
import { BenefitsBody } from "../Benefits";
import { CostsBody } from "../Costs";
import { useInputs, usePipelines, useReviewStatus, useStartPipeline } from "../../lib/queries";
import { narrativeState } from "../../lib/stages";
import { AGENTS, type CaseDetail } from "../../lib/types";

const AGENT_ROLE: Record<string, string> = {
  scoper: "Defines the scope", cost_modeller: "Proposes implementation and running costs", benefit_modeller: "Proposes savings and benefits",
  risk_sensitivity: "Flags risks and builds the three scenarios", output_builder: "Writes the report narrative",
};

/** Stage 3. One button runs all five agents; everything they propose is reviewed, edited, accepted or rejected here. */
export function StageAnalysis({ c, readOnly, onNext }: { c: CaseDetail; readOnly: boolean; onNext: () => void }) {
  const inputs = useInputs(c.id);
  const pipelines = usePipelines(c.id);
  const review = useReviewStatus(c.id);
  const start = useStartPipeline(c.id);
  const [monitorId, setMonitorId] = useState<string | null>(null);
  const [manual, setManual] = useState<"costs" | "benefits" | "assumptions" | null>(null);
  const runs = pipelines.data?.items ?? [];
  const activeId = monitorId ?? runs[0]?.id ?? null;
  const running = runs.some((p) => p.status === "queued" || p.status === "running");
  const confirmed = narrativeState(inputs.data ?? []).confirmed || !!c.scope_summary;
  const pend = review.data?.pending;
  const pending = pend ? pend.cost_items + pend.benefit_items + pend.assumptions + pend.risks + pend.scenarios : 0;
  const hasModel = c.counts.costs + c.counts.benefits > 0;

  if (pipelines.isLoading || inputs.isLoading) return <LoadingBlock text="Loading the AI analysis…" />;
  if (pipelines.isError) return <ErrorState error={pipelines.error} onRetry={() => pipelines.refetch()} title="Could not load the AI analysis" />;
  return (
    <div className="space-y-6">
      <Card title="Run the AI analysis">
        <p className="text-sm text-slate-600">Five AI agents work through your business case in turn. They only <strong>propose</strong>: you review every cost, benefit and risk below, and the numbers are calculated by the system, not by the AI.</p>
        <ol className="mt-4 grid gap-2 sm:grid-cols-5">
          {AGENTS.map((a, i) => (
            <li key={a} className="rounded-lg border border-slate-200 p-3"><p className="text-xs font-semibold text-brand-700">Step {i + 1}</p><p className="text-sm font-medium text-slate-900">{agentLabel(a)}</p><p className="mt-0.5 text-xs text-slate-500">{AGENT_ROLE[a]}</p></li>
          ))}
        </ol>
        {!confirmed && <p role="status" className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">Confirm the extracted information first. <Link className="font-medium underline" to={`/cases/${c.id}/review`}>Go to step 2</Link></p>}
        {running && <p role="status" className="mt-4 text-sm text-amber-700">The analysis is running. This page updates by itself.</p>}
        <div className="mt-4"><MutationError error={start.error} onReload={() => start.reset()} /></div>
        <div className="mt-4">
          <Button loading={start.isPending} disabled={readOnly || running || !confirmed}
            onClick={() => start.mutate({ agents: [...AGENTS] }, { onSuccess: (r) => setMonitorId(r.id) })}><Play className="h-4 w-4" />{runs.length ? "Run the AI analysis again" : "Run AI analysis"}</Button>
        </div>
      </Card>

      {activeId && <Monitor c={c} id={activeId} readOnly={readOnly} onOther={setMonitorId} />}

      {(hasModel || pending > 0) && (
        <section aria-label="AI proposals" className="space-y-4">
          <div><h2 className="flex items-center gap-2 text-base font-semibold text-slate-900"><Bot className="h-4 w-4" aria-hidden />Review the AI proposals</h2>
            <p className="text-sm text-slate-500">Accept, edit or reject each proposal. Only accepted items count in the financial results.</p></div>
          <ProposalReviewBody caseId={c.id} readOnly={readOnly} />
          <Risks caseId={c.id} readOnly={readOnly} />
          <Scenarios caseId={c.id} readOnly={readOnly} />
        </section>
      )}

      <Card title="Add or change items yourself">
        <p className="mb-3 text-sm text-slate-600">Know a figure the AI missed? Add it directly. Your own entries are accepted straight away.</p>
        <div className="flex flex-wrap gap-2">
          {(["costs", "benefits", "assumptions"] as const).map((k) => <Button key={k} variant={manual === k ? "primary" : "secondary"} onClick={() => setManual(manual === k ? null : k)}>{manual === k ? "Hide " : "Edit "}{k}</Button>)}
        </div>
        <div className="mt-4">
          {manual === "costs" && <CostsBody caseId={c.id} currency={c.currency} readOnly={readOnly} />}
          {manual === "benefits" && <BenefitsBody caseId={c.id} currency={c.currency} readOnly={readOnly} />}
          {manual === "assumptions" && <AssumptionsBody caseId={c.id} readOnly={readOnly} />}
        </div>
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-500">{pending > 0 ? `${pending} proposal(s) still need a decision.` : ""}</p>
        <Button onClick={onNext} disabled={!hasModel}>Continue to financial analysis<ArrowRight className="h-4 w-4" /></Button>
      </div>
    </div>
  );
}
