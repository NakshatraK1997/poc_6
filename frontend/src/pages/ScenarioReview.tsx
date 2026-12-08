import { Check, Play, X } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { ItemStatusBadge } from "../components/items";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingBlock, MutationError, PageHeader, Table, Td, Th } from "../components/ui";
import { label, money, percent } from "../lib/format";
import { rowErrors, sourceRefText } from "../lib/review";
import { useAnalysis, useItemMutations, useRisks, useRunAnalysis, useScenarios, useSensitivity } from "../lib/queries";
import type { AnalysisOut, CaseDetail, Risk, Scenario } from "../lib/types";
import { payback } from "./Analysis";

const ORDER = ["worst", "expected", "best"];

export function ScenarioReview() {
  return (
    <div>
      <PageHeader title="Scenario Review" subtitle="Compare the worst, expected and best case results, and decide on the proposed risks and scenarios." />
      <CaseGate>{(c, readOnly) => <><WorkflowStepper caseId={c.id} /><Body c={c} readOnly={readOnly} /></>}</CaseGate>
    </div>
  );
}

function Body({ c, readOnly }: { c: CaseDetail; readOnly: boolean }) {
  return (
    <div className="space-y-6">
      <Comparison c={c} readOnly={readOnly} />
      <Risks caseId={c.id} readOnly={readOnly} />
      <Scenarios caseId={c.id} readOnly={readOnly} />
    </div>
  );
}

// ------------------------------------------------------------------ (a) comparison, (c) run analysis
function Comparison({ c, readOnly }: { c: CaseDetail; readOnly: boolean }) {
  const q = useAnalysis(c.id);
  const run = useRunAnalysis(c.id);
  const button = <Button onClick={() => run.mutate()} loading={run.isPending} disabled={readOnly}><Play className="h-4 w-4" />{q.data ? "Re-run financial analysis" : "Run financial analysis"}</Button>;
  return (
    <div className="space-y-3">
      <MutationError error={run.error} onReload={() => run.reset()} />
      {q.isLoading ? <LoadingBlock text="Loading analysis…" /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the analysis" />
        : !q.data ? <EmptyState title="No analysis yet" description="Run the financial analysis to compare scenarios. It uses accepted costs and benefits only." action={button} />
        : <Results a={q.data} actions={button} />}
    </div>
  );
}

function Results({ a, actions }: { a: AnalysisOut; actions: React.ReactNode }) {
  const cur = a.config.currency;
  const sens = useSensitivity(a.id);
  const rows = [...a.scenarios].sort((x, y) => ORDER.indexOf(x.kind) - ORDER.indexOf(y.kind));
  return (
    <>
      {a.stale && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">This analysis is stale: the case changed after it was calculated. Re-run the financial analysis before relying on these figures.</p>}
      <Card title="Scenario comparison" actions={actions}>
        <Table caption="Scenario comparison">
          <thead><tr><Th>Scenario</Th><Th>Total costs</Th><Th>Total benefits</Th><Th>Net benefit</Th><Th>ROI</Th><Th>NPV</Th><Th>Payback</Th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((s) => (
              <tr key={s.id}>
                <Td className="font-medium">{s.name}</Td><Td>{money(s.total_costs, cur)}</Td><Td>{money(s.total_benefits, cur)}</Td><Td>{money(s.net_benefit, cur)}</Td>
                <Td>{s.roi === null ? "n/a" : percent(s.roi)}</Td><Td>{s.npv === null ? "Not calculated" : money(s.npv, cur)}</Td>
                <Td>{payback(s)}<span className="block text-xs text-slate-500">Status: {label(s.payback_status)}</span></Td>
              </tr>
            ))}
          </tbody>
        </Table>
        <p className="mt-3 text-xs text-slate-500">Every figure is a stored result of the backend engine ({a.engine_version}); nothing is calculated in the browser.</p>
      </Card>
      <Card title="Top sensitivity drivers">
        {sens.isLoading ? <LoadingBlock text="Loading sensitivity…" /> : sens.isError ? <ErrorState error={sens.error} onRetry={() => sens.refetch()} title="Could not load the sensitivity results" />
          : sens.data!.items.length === 0 ? <EmptyState title="No sensitivity results" description="The analysis did not produce sensitivity drivers." />
          : (
            <Table caption="Sensitivity drivers">
              <thead><tr><Th>Rank</Th><Th>Driver</Th><Th>Parameter</Th><Th>Net benefit (low)</Th><Th>Net benefit (high)</Th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {sens.data!.items.map((s, i) => <tr key={i}><Td>{s.rank ?? "—"}</Td><Td>{s.driver_label}</Td><Td>{label(s.parameter)}</Td><Td>{money(s.net_benefit_low, cur)}</Td><Td>{money(s.net_benefit_high, cur)}</Td></tr>)}
              </tbody>
            </Table>
          )}
      </Card>
    </>
  );
}

// ------------------------------------------------------------------ (b) risks and scenarios
function Decide({ proposed, busy, readOnly, name, onDecide }: { proposed: boolean; busy: boolean; readOnly: boolean; name: string; onDecide: (s: "accepted" | "rejected") => void }) {
  if (!proposed || readOnly) return null;
  return (
    <div className="flex gap-2">
      <Button variant="secondary" disabled={busy} aria-label={`Accept ${name}`} onClick={() => onDecide("accepted")}><Check className="h-4 w-4" />Accept</Button>
      <Button variant="ghost" disabled={busy} aria-label={`Reject ${name}`} onClick={() => onDecide("rejected")}><X className="h-4 w-4" />Reject</Button>
    </div>
  );
}
const RowErrors = ({ errors }: { errors?: string[] }) => errors ? <ul role="alert" className="mt-2 list-disc rounded bg-red-50 px-6 py-2 text-xs text-red-700">{errors.map((e, i) => <li key={i}>{e}</li>)}</ul> : null;
const byStatus = <T extends { status: string }>(rows: T[]) => [...rows.filter((r) => r.status === "proposed"), ...rows.filter((r) => r.status !== "proposed")];

export function Risks({ caseId, readOnly }: { caseId: string; readOnly: boolean }) {
  const q = useRisks(caseId);
  const m = useItemMutations<Risk>(caseId, "risks");
  const errors = rowErrors(m.review.error, m.review.variables);
  const decide = (id: string, status: "accepted" | "rejected") => m.review.mutate([{ id, status }]);
  return (
    <Card title="Risks">
      {q.isLoading ? <LoadingBlock text="Loading risks…" /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load risks" />
        : q.data!.length === 0 ? <EmptyState title="No risks yet" description="Run the Risk & Sensitivity agent on the AI Analysis page to get proposals." />
        : (
          <ul className="divide-y divide-slate-100">
            {byStatus(q.data!).map((r) => (
              <li key={r.id} data-testid="risk-row" className="py-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-slate-900">{r.title}</p>
                    <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500"><ItemStatusBadge status={r.status} source={r.source_type} />
                      {r.category && <span>{label(r.category)}</span>}<Badge>Likelihood: {label(r.likelihood)}</Badge><Badge>Impact: {label(r.impact)}</Badge></p>
                    {r.description && <p className="mt-2 text-sm text-slate-700">{r.description}</p>}
                    <dl className="mt-2 space-y-0.5 text-xs text-slate-600">
                      <div><dt className="inline font-medium">Mitigation: </dt><dd className="inline">{r.mitigation || "—"}</dd></div>
                      <div><dt className="inline font-medium">Affected drivers: </dt><dd className="inline">{r.affected_driver_refs.length ? r.affected_driver_refs.map((d) => `${label(d.type)} ${d.id}`).join(", ") : "—"}</dd></div>
                      {r.source_refs.length > 0 && <div><dt className="inline font-medium">Sources: </dt><dd className="inline">{r.source_refs.map(sourceRefText).join("; ")}</dd></div>}
                    </dl>
                  </div>
                  <Decide proposed={r.status === "proposed"} busy={m.review.isPending} readOnly={readOnly} name={r.title} onDecide={(s) => decide(r.id, s)} />
                </div>
                <RowErrors errors={errors[r.id]} />
              </li>
            ))}
          </ul>
        )}
      <div className="mt-3"><MutationError error={m.review.error && Object.keys(errors).length === 0 ? m.review.error : null} /></div>
    </Card>
  );
}

export function Scenarios({ caseId, readOnly }: { caseId: string; readOnly: boolean }) {
  const q = useScenarios(caseId);
  const m = useItemMutations<Scenario>(caseId, "scenarios");
  const errors = rowErrors(m.review.error, m.review.variables);
  const decide = (id: string, status: "accepted" | "rejected") => m.review.mutate([{ id, status }]);
  return (
    <Card title="Scenarios">
      {q.isLoading ? <LoadingBlock text="Loading scenarios…" /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load scenarios" />
        : q.data!.length === 0 ? <EmptyState title="No scenarios yet" description="Scenarios are created with the case or proposed by the Risk & Sensitivity agent." />
        : (
          <ul className="divide-y divide-slate-100">
            {byStatus(q.data!).map((s) => (
              <li key={s.id} data-testid="scenario-row" className="py-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-slate-900">{s.name} <span className="text-xs font-normal text-slate-500">({label(s.kind)})</span></p>
                    <p className="mt-1"><ItemStatusBadge status={s.status} source={s.source_type} /></p>
                    {s.description && <p className="mt-2 text-sm text-slate-700">{s.description}</p>}
                    {s.rationale && <p className="mt-1 text-sm text-slate-700"><span className="font-medium">Rationale: </span>{s.rationale}</p>}
                    {s.adjustments.length > 0 && (
                      <ul className="mt-2 space-y-0.5 text-xs text-slate-600">{s.adjustments.map((a) => (
                        <li key={a.id}>{label(a.target_type)}{a.target_key ? ` ${a.target_key}` : ""} · {label(a.parameter)}: <span className="font-mono">{a.value}</span>{a.rationale ? ` — ${a.rationale}` : ""}</li>
                      ))}</ul>
                    )}
                  </div>
                  <Decide proposed={s.status === "proposed"} busy={m.review.isPending} readOnly={readOnly} name={s.name} onDecide={(st) => decide(s.id, st)} />
                </div>
                <RowErrors errors={errors[s.id]} />
              </li>
            ))}
          </ul>
        )}
      <div className="mt-3"><MutationError error={m.review.error && Object.keys(errors).length === 0 ? m.review.error : null} /></div>
    </Card>
  );
}
