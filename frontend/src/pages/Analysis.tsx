import { Play } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingBlock, MutationError, PageHeader, Table, Td, Th } from "../components/ui";
import { label, money, percent } from "../lib/format";
import { useAnalysis, useRunAnalysis } from "../lib/queries";
import type { AnalysisOut, CaseDetail, ScenarioResultOut } from "../lib/types";

/**
 * Shows the stored results of the backend financial engine (GET/POST /business-cases/{id}/analysis).
 * Nothing is calculated in the browser: every figure below is a string produced by the backend and is only formatted for display.
 */
export function Analysis() {
  return (
    <div>
      <PageHeader title="Financial Analysis" subtitle="ROI, NPV, payback and scenarios, calculated by the backend from accepted costs and benefits." />
      <CaseGate include="scenarios">{(c, readOnly) => <><WorkflowStepper caseId={c.id} /><AnalysisBody c={c} readOnly={readOnly} /></>}</CaseGate>
    </div>
  );
}

export const payback = (r: ScenarioResultOut) =>
  r.payback_status === "reached" ? `${r.payback_months} months` : r.payback_status === "immediate" ? "Immediate" : r.payback_status === "not_reached" ? "Not reached in horizon" : "No benefits";

export function AnalysisBody({ c, readOnly }: { c: CaseDetail; readOnly: boolean }) {
  const q = useAnalysis(c.id);
  const run = useRunAnalysis(c.id);
  const runButton = (
    <Button onClick={() => run.mutate()} loading={run.isPending} disabled={readOnly}><Play className="h-4 w-4" />{q.data ? "Re-run analysis" : "Run analysis"}</Button>
  );
  return (
    <div className="space-y-4">
      <MutationError error={run.error} onReload={() => run.reset()} />
      {q.isLoading ? <LoadingBlock text="Loading analysis…" />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the analysis" />
        : !q.data ? <EmptyState title="No analysis yet" description="Run the analysis once you have accepted cost and benefit items. The backend validates the model and calculates every scenario."
            action={runButton} />
        : <Results a={q.data} actions={runButton} />}
      <Card title="Scenario definitions">
        {!c.scenarios || c.scenarios.length === 0 ? <EmptyState title="No scenarios defined" description="Scenarios are created by the backend when a case is created." /> : (
          <Table caption="Scenarios">
            <thead><tr><Th>Scenario</Th><Th>Kind</Th><Th>Status</Th><Th>Adjustments</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {c.scenarios.map((s) => (
                <tr key={s.id}>
                  <Td><p className="font-medium">{s.name}</p>{s.description && <p className="text-xs text-slate-500">{s.description}</p>}</Td>
                  <Td>{label(s.kind)}</Td><Td><Badge tone={s.status === "accepted" ? "green" : "amber"}>{label(s.status)}</Badge></Td>
                  <Td>{s.adjustments.length === 0 ? "—" : (
                    <ul className="space-y-0.5 text-xs">{s.adjustments.map((a) => (
                      <li key={a.id}>{label(a.target_type)}{a.target_key ? ` ${a.target_key}` : ""} · {label(a.parameter)}: <span className="font-mono">{a.value}</span></li>
                    ))}</ul>)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </div>
  );
}

function Results({ a, actions }: { a: AnalysisOut; actions: React.ReactNode }) {
  const cur = a.config.currency;
  const expected = a.scenarios.find((s) => s.kind === "expected");
  return (
    <>
      {a.stale && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">The case changed after this analysis was calculated. Re-run the analysis before generating a report.</p>}
      {a.analysis_scope !== "combined" && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">Preliminary analysis ({label(a.analysis_scope)}): reports and approval need both costs and benefits.</p>}
      <Card title="Results by scenario" actions={actions}>
        <Table caption="Scenario results">
          <thead><tr><Th>Scenario</Th><Th>Total costs</Th><Th>Total benefits</Th><Th>Net benefit</Th><Th>ROI</Th><Th>NPV</Th><Th>Payback</Th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {a.scenarios.map((s) => (
              <tr key={s.id}>
                <Td className="font-medium">{s.name}</Td><Td>{money(s.total_costs, cur)}</Td><Td>{money(s.total_benefits, cur)}</Td><Td>{money(s.net_benefit, cur)}</Td>
                <Td>{s.roi === null ? "n/a" : percent(s.roi)}</Td><Td>{s.npv === null ? "Not calculated" : money(s.npv, cur)}</Td><Td>{payback(s)}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
        <p className="mt-3 text-xs text-slate-500">Engine {a.engine_version} · {a.config.horizon_months} months · calculated {new Date(a.created_at).toLocaleString()}. NPV needs a discount rate on the case.</p>
      </Card>
      {a.warnings.length > 0 && (
        <Card title="Warnings"><ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">{a.warnings.map((w, i) => <li key={i}>{w.message}</li>)}</ul></Card>
      )}
      {expected && expected.annual_summary.length > 0 && (
        <Card title="Expected case by year">
          <Table caption="Annual summary">
            <thead><tr><Th>Year</Th><Th>Costs</Th><Th>Benefits</Th><Th>Net</Th><Th>Cumulative</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {expected.annual_summary.map((y) => <tr key={y.year}><Td>Year {y.year}</Td><Td>{money(y.costs, cur)}</Td><Td>{money(y.benefits, cur)}</Td><Td>{money(y.net, cur)}</Td><Td>{money(y.cumulative, cur)}</Td></tr>)}
            </tbody>
          </Table>
        </Card>
      )}
      {a.sensitivity.length > 0 && (
        <Card title="Sensitivity (effect on net benefit)">
          <Table caption="Sensitivity">
            <thead><tr><Th>Rank</Th><Th>Driver</Th><Th>Parameter</Th><Th>Low</Th><Th>High</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {a.sensitivity.map((s, i) => <tr key={i}><Td>{s.rank ?? "—"}</Td><Td>{s.driver_label}</Td><Td>{label(s.parameter)}</Td><Td>{money(s.net_benefit_low, cur)}</Td><Td>{money(s.net_benefit_high, cur)}</Td></tr>)}
            </tbody>
          </Table>
        </Card>
      )}
    </>
  );
}
