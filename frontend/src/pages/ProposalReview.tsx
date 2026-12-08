import { useState } from "react";
import { Check, Pencil, X } from "lucide-react";
import clsx from "clsx";
import { CaseGate } from "../components/CaseGate";
import { ItemStatusBadge } from "../components/items";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { Badge, Button, Card, ConfirmDialog, EmptyState, ErrorState, LoadingBlock, MutationError, PageHeader } from "../components/ui";
import { label } from "../lib/format";
import { rowErrors, sourceRefText } from "../lib/review";
import { useAssumptions, useBenefits, useCosts, useItemMutations } from "../lib/queries";
import type { Assumption, BenefitItem, CostItem } from "../lib/types";
import { AssumptionModal } from "./Assumptions";
import { BenefitModal } from "./Benefits";
import { CostModal } from "./Costs";

type Row = CostItem | BenefitItem | Assumption;
type Tab = "cost-items" | "benefit-items" | "assumptions";
const TABS: { key: Tab; title: string; noun: string }[] = [
  { key: "cost-items", title: "Cost items", noun: "cost item(s)" },
  { key: "benefit-items", title: "Benefit items", noun: "benefit item(s)" },
  { key: "assumptions", title: "Assumptions", noun: "assumption(s)" },
];

const rowTitle = (r: Row) => ("statement" in r ? r.statement : r.name);
const hasEstimate = (r: Row): r is CostItem | BenefitItem => "uncertainty_low_rate" in r;

/** What a reviewer cannot see for a proposal: source, estimation range, rationale and confidence (assumptions only carry a source). */
export function missingTraceability(r: Row): string[] {
  const missing: string[] = [];
  if (!r.source_refs || r.source_refs.length === 0) missing.push("source");
  if (hasEstimate(r)) {
    if (r.uncertainty_low_rate === null || r.uncertainty_high_rate === null) missing.push("range");
    if (!r.rationale?.trim()) missing.push("rationale");
    if (!r.confidence) missing.push("confidence");
  }
  return missing;
}

export function ProposalReview() {
  return (
    <div>
      <PageHeader title="Proposal Review" subtitle="AI proposals are never accepted automatically. Accept, edit or reject each one yourself." />
      <CaseGate>{(c, readOnly) => <><WorkflowStepper caseId={c.id} /><ProposalReviewBody caseId={c.id} readOnly={readOnly} /></>}</CaseGate>
    </div>
  );
}

export function ProposalReviewBody({ caseId, readOnly }: { caseId: string; readOnly: boolean }) {
  const [tab, setTab] = useState<Tab>("cost-items");
  const queries = { "cost-items": useCosts(caseId), "benefit-items": useBenefits(caseId), assumptions: useAssumptions(caseId) };
  const proposed = (t: Tab) => (queries[t].data ?? []).filter((r) => r.status === "proposed").length;
  const q = queries[tab];
  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="Proposal types" className="flex gap-1 border-b border-slate-200">
        {TABS.map((t) => (
          <button key={t.key} role="tab" id={`tab-${t.key}`} aria-selected={tab === t.key} aria-controls="proposal-panel" onClick={() => setTab(t.key)}
            className={clsx("-mb-px border-b-2 px-4 py-2 text-sm font-medium", tab === t.key ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-700")}>
            {t.title}{proposed(t.key) > 0 && <span className="ml-2"><Badge tone="amber">{proposed(t.key)} proposed</Badge></span>}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="proposal-panel" aria-labelledby={`tab-${tab}`}>
        {q.isLoading ? <LoadingBlock text="Loading proposals…" />
          : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the items" />
          : <ReviewList key={tab} caseId={caseId} collection={tab} items={q.data as Row[]} readOnly={readOnly} noun={TABS.find((t) => t.key === tab)!.noun} />}
      </div>
    </div>
  );
}

function ReviewList({ caseId, collection, items, readOnly, noun }: { caseId: string; collection: Tab; items: Row[]; readOnly: boolean; noun: string }) {
  const m = useItemMutations<Row>(caseId, collection);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState<"accepted" | "rejected" | null>(null);
  const [editing, setEditing] = useState<Row | null>(null);
  // proposed rows first; the rest keep the server order
  const sorted = [...items.filter((r) => r.status === "proposed"), ...items.filter((r) => r.status !== "proposed")];
  const errors = rowErrors(m.review.error, m.review.variables);
  const busy = m.review.isPending;
  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const decide = (id: string, status: "accepted" | "rejected") => m.review.mutate([{ id, status }]);
  const pickedIds = sorted.filter((r) => selected.has(r.id) && r.status === "proposed").map((r) => r.id);

  if (items.length === 0) return <EmptyState title="Nothing to review" description={`There are no ${noun} on this case yet. Run the AI Analysis or add items on the modelling pages.`} />;
  return (
    <Card title={`${items.filter((r) => r.status === "proposed").length} proposed of ${items.length}`}
      actions={!readOnly && (
        <>
          <Button variant="secondary" disabled={pickedIds.length === 0 || busy} onClick={() => setConfirm("accepted")}><Check className="h-4 w-4" />Accept selected ({pickedIds.length})</Button>
          <Button variant="ghost" disabled={pickedIds.length === 0 || busy} onClick={() => setConfirm("rejected")}><X className="h-4 w-4" />Reject selected ({pickedIds.length})</Button>
        </>
      )}>
      {!confirm && <div className="mb-3"><MutationError error={m.review.error && Object.keys(errors).length === 0 ? m.review.error : null} /></div>}
      <ul className="divide-y divide-slate-100">
        {sorted.map((r) => {
          const proposed = r.status === "proposed";
          const missing = proposed ? missingTraceability(r) : [];
          return (
            <li key={r.id} data-testid="review-row" className="py-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex min-w-0 flex-1 items-start gap-3">
                  {proposed && !readOnly && <input type="checkbox" aria-label={`Select ${rowTitle(r)}`} className="mt-1 h-4 w-4 rounded border-slate-300" checked={selected.has(r.id)} onChange={() => toggle(r.id)} />}
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-slate-900">{rowTitle(r)}</p>
                    <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                      <ItemStatusBadge status={r.status} source={r.source_type} />
                      {"category" in r && r.category && <span>{label(r.category)}</span>}
                      {proposed && hasEstimate(r) && r.evidence_type === "ai_inferred" && <Badge tone="amber">Unverified AI estimate - not a quote</Badge>}
                      {missing.length > 0 && <Badge tone="red">Missing {missing.join(" / ")}</Badge>}
                    </p>
                  </div>
                </div>
                {proposed && !readOnly && (
                  <div className="flex gap-2">
                    <Button variant="secondary" disabled={busy} aria-label={`Accept ${rowTitle(r)}`} onClick={() => decide(r.id, "accepted")}><Check className="h-4 w-4" />Accept</Button>
                    <Button variant="secondary" disabled={busy} aria-label={`Edit ${rowTitle(r)}`} onClick={() => setEditing(r)}><Pencil className="h-4 w-4" />Edit</Button>
                    <Button variant="ghost" disabled={busy} aria-label={`Reject ${rowTitle(r)}`} onClick={() => decide(r.id, "rejected")}><X className="h-4 w-4" />Reject</Button>
                  </div>
                )}
              </div>
              {errors[r.id] && <ul role="alert" className="mt-2 list-disc rounded bg-red-50 px-6 py-2 text-xs text-red-700">{errors[r.id].map((e, i) => <li key={i}>{e}</li>)}</ul>}
              {proposed && <Traceability r={r} />}
            </li>
          );
        })}
      </ul>
      {confirm && (
        <ConfirmDialog title={confirm === "accepted" ? "Accept selected proposals" : "Reject selected proposals"} danger={confirm === "rejected"} confirmLabel={confirm === "accepted" ? "Accept" : "Reject"}
          loading={busy} error={m.review.error}
          message={<>{confirm === "accepted" ? "Accept" : "Reject"} <strong>{pickedIds.length}</strong> selected {noun}? {confirm === "accepted" ? "Accepted rows enter the financial model." : "Rejected rows are excluded from the model."}</>}
          onClose={() => { setConfirm(null); m.review.reset(); }}
          onConfirm={() => m.review.mutate(pickedIds.map((id) => ({ id, status: confirm })), { onSuccess: () => { setSelected(new Set()); setConfirm(null); } })} />
      )}
      {editing && collection === "cost-items" && <CostModal caseId={caseId} item={editing as CostItem} offerAccept onClose={() => setEditing(null)} />}
      {editing && collection === "benefit-items" && <BenefitModal caseId={caseId} item={editing as BenefitItem} offerAccept onClose={() => setEditing(null)} />}
      {editing && collection === "assumptions" && <AssumptionModal caseId={caseId} item={editing as Assumption} offerAccept onClose={() => setEditing(null)} />}
    </Card>
  );
}

const D = ({ k, children }: { k: string; children: React.ReactNode }) => (
  <div className="sm:grid sm:grid-cols-3 sm:gap-2"><dt className="text-slate-500">{k}</dt><dd className="sm:col-span-2 text-slate-800">{children || "—"}</dd></div>
);

/** Why the AI proposed this row: all values are the stored fields, shown as returned. */
function Traceability({ r }: { r: Row }) {
  const est = hasEstimate(r) ? r : null;
  return (
    <dl aria-label={`Traceability for ${rowTitle(r)}`} className="mt-3 space-y-1 rounded-lg bg-slate-50 p-3 text-xs">
      <D k="Source type">{label(r.source_type)}</D>
      {est && <D k="Evidence">{label(est.evidence_type)}</D>}
      {est && <D k="Confidence">{label(est.confidence)}</D>}
      {est && <D k="Estimation range">{est.uncertainty_low_rate !== null && est.uncertainty_high_rate !== null ? `${est.uncertainty_low_rate}× to ${est.uncertainty_high_rate}× the expected value` : ""}</D>}
      {est && <D k="Rationale">{est.rationale}</D>}
      <D k="Sources">{r.source_refs.length > 0 && <ul className="list-disc pl-4">{r.source_refs.map((s, i) => <li key={i}>{sourceRefText(s)}</li>)}</ul>}</D>
      <D k="Agent run">{r.agent_run_id && <span className="font-mono">{r.agent_run_id}</span>}</D>
    </dl>
  );
}
