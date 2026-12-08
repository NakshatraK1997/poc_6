import { ArrowRight, Play } from "lucide-react";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingBlock, MutationError, Table, Td, Th } from "../../components/ui";
import { money, percent } from "../../lib/format";
import { useAnalysis, useRunAnalysis } from "../../lib/queries";
import { payback } from "../Analysis";
import type { AnalysisOut, CaseDetail, ScenarioResultOut } from "../../lib/types";

const SCENARIO_LABEL: Record<string, string> = { worst: "Conservative", expected: "Expected", best: "Optimistic" };
const ORDER = ["worst", "expected", "best"];
const scenarioName = (s: ScenarioResultOut) => SCENARIO_LABEL[s.kind] ?? s.name;

/** Stage 4. Every figure is a string produced by the backend engine; this page only formats it. */
export function StageFinancials({ c, readOnly, onNext }: { c: CaseDetail; readOnly: boolean; onNext: () => void }) {
  const q = useAnalysis(c.id);
  const run = useRunAnalysis(c.id);
  const button = (primary = false) => (
    <Button variant={primary ? "primary" : "secondary"} onClick={() => run.mutate()} loading={run.isPending} disabled={readOnly}><Play className="h-4 w-4" />{q.data ? "Recalculate" : "Calculate financial results"}</Button>
  );
  return (
    <div className="space-y-6">
      <MutationError error={run.error} onReload={() => run.reset()} />
      {q.isLoading ? <LoadingBlock text="Loading the financial results…" />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the financial results" />
        : !q.data ? <EmptyState title="No financial results yet" description="The system calculates costs, savings, ROI and payback from the items you accepted. Calculate them now." action={button(true)} />
        : <Dashboard a={q.data} action={button()} onNext={onNext} />}
    </div>
  );
}

function Tile({ k, v, note }: { k: string; v: string; note?: string }) {
  return <div className="rounded-xl border border-slate-200 bg-white p-4"><p className="text-xs font-medium text-slate-500">{k}</p><p className="mt-1 text-xl font-semibold tracking-tight text-slate-900">{v}</p>{note && <p className="mt-0.5 text-xs text-slate-400">{note}</p>}</div>;
}

function Dashboard({ a, action, onNext }: { a: AnalysisOut; action: React.ReactNode; onNext: () => void }) {
  const cur = a.config.currency;
  const rows = [...a.scenarios].sort((x, y) => ORDER.indexOf(x.kind) - ORDER.indexOf(y.kind));
  const e = rows.find((s) => s.kind === "expected") ?? rows[0];
  const rr = e?.run_rate;
  return (
    <>
      {a.stale && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">The case changed after these results were calculated. Recalculate before you generate the report.</p>}
      {a.analysis_scope !== "combined" && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">These results are preliminary: a report needs both costs and benefits. Add the missing side in step 3.</p>}
      {e && (
        <section aria-label="Expected case" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-base font-semibold text-slate-900">Expected case <Badge tone="amber">DRAFT</Badge></h2>{action}</div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Tile k="Implementation cost" v={money(e.initial_investment, cur)} note="One-time" />
            <Tile k="Monthly operating cost" v={rr ? money(rr.monthly_operating_cost, cur) : "—"} note={rr?.basis} />
            <Tile k="Annual operating cost" v={rr ? money(rr.annual_operating_cost, cur) : "—"} note={rr?.basis} />
            <Tile k="Expected annual savings" v={rr ? money(rr.annual_savings, cur) : "—"} note={rr?.basis} />
            <Tile k="Net benefit" v={money(e.net_benefit, cur)} note={`Over ${a.config.horizon_months} months`} />
            <Tile k="ROI" v={e.roi === null ? "n/a" : percent(e.roi)} note={`Payback: ${payback(e)}`} />
          </div>
        </section>
      )}
      <Card title="Conservative, expected and optimistic">
        <Table caption="Scenario comparison">
          <thead><tr><Th>Result</Th>{rows.map((s) => <Th key={s.id}>{scenarioName(s)}</Th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">
            {([
              ["Implementation cost", (s: ScenarioResultOut) => money(s.initial_investment, cur)],
              ["Annual operating cost", (s: ScenarioResultOut) => (s.run_rate ? money(s.run_rate.annual_operating_cost, cur) : "—")],
              ["Annual savings", (s: ScenarioResultOut) => (s.run_rate ? money(s.run_rate.annual_savings, cur) : "—")],
              ["Net benefit", (s: ScenarioResultOut) => money(s.net_benefit, cur)],
              ["ROI", (s: ScenarioResultOut) => (s.roi === null ? "n/a" : percent(s.roi))],
              ["Payback", (s: ScenarioResultOut) => payback(s)],
            ] as const).map(([name, f]) => <tr key={name}><Td className="font-medium">{name}</Td>{rows.map((s) => <Td key={s.id}>{f(s)}</Td>)}</tr>)}
          </tbody>
        </Table>
        <p className="mt-3 text-xs text-slate-500">All figures are calculated by the system from the accepted items and recorded assumptions, over {a.config.horizon_months} months. Operating cost and savings are the run-rate of the final year. Calculated {new Date(a.created_at).toLocaleString()}.</p>
      </Card>
      {a.warnings.length > 0 && <Card title="Things to be aware of"><ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">{a.warnings.map((w, i) => <li key={i}>{w.message}</li>)}</ul></Card>}
      <div className="flex justify-end"><Button onClick={onNext} disabled={a.stale || a.analysis_scope !== "combined"}>Continue to the report<ArrowRight className="h-4 w-4" /></Button></div>
    </>
  );
}
