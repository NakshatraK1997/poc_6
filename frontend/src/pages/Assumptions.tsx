import { useState } from "react";
import { Check, Plus, X } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { DeleteItemDialog, ItemStatusBadge, RowActions } from "../components/items";
import { Badge, Button, Card, CheckboxField, EmptyState, ErrorState, LoadingBlock, Modal, MutationError, PageHeader, SelectField, Table, Td, TextArea, Th } from "../components/ui";
import { ApiError } from "../lib/api";
import { assumptionFormFromItem, assumptionPayload, emptyAssumptionForm, type AssumptionForm } from "../lib/payloads";
import { useAssumptions, useBenefits, useCosts, useInputs, useItemMutations } from "../lib/queries";
import { label } from "../lib/format";
import { ASSUMPTION_CATEGORIES, IMPACT_LEVELS, LINKED_ENTITY_TYPES, type Assumption } from "../lib/types";

export function Assumptions() {
  return (
    <div>
      <PageHeader title="Assumptions" subtitle="Record, review and manage the assumptions behind the case." />
      <CaseGate>{(c, readOnly) => <AssumptionsBody caseId={c.id} readOnly={readOnly} />}</CaseGate>
    </div>
  );
}

export function AssumptionsBody({ caseId, readOnly }: { caseId: string; readOnly: boolean }) {
  const q = useAssumptions(caseId);
  const m = useItemMutations<Assumption>(caseId, "assumptions");
  const [editing, setEditing] = useState<Assumption | "new" | null>(null);
  const [deleting, setDeleting] = useState<Assumption | null>(null);
  const items = q.data ?? [];
  const proposed = items.filter((a) => a.status === "proposed");
  const decide = (id: string, status: "accepted" | "rejected") => m.review.mutate([{ id, status }]);

  return (
    <div className="space-y-6">
      {proposed.length > 0 && (
        <Card title={`Proposed assumptions awaiting review (${proposed.length})`}>
          <ul className="divide-y divide-slate-100">
            {proposed.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0 flex-1"><p className="text-sm">{a.statement}</p><p className="mt-1 text-xs text-slate-500">Source: {label(a.source_type)}</p></div>
                {!readOnly && (
                  <div className="flex gap-2">
                    <Button variant="secondary" disabled={m.review.isPending} onClick={() => decide(a.id, "accepted")}><Check className="h-4 w-4" />Accept</Button>
                    <Button variant="ghost" disabled={m.review.isPending} onClick={() => decide(a.id, "rejected")}><X className="h-4 w-4" />Reject</Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
          <div className="mt-3"><MutationError error={m.review.error} /></div>
        </Card>
      )}
      <Card title="All assumptions" actions={!readOnly && <Button onClick={() => setEditing("new")}><Plus className="h-4 w-4" />Add assumption</Button>}>
        {q.isLoading ? <LoadingBlock text="Loading assumptions…" /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load assumptions" />
          : items.length === 0 ? <EmptyState title="No assumptions yet" description="Document what you assume about scope, volumes, costs and adoption." action={!readOnly ? <Button onClick={() => setEditing("new")}>Add assumption</Button> : undefined} />
          : (
            <Table caption="Assumptions">
              <thead><tr><Th>Statement</Th><Th>Category</Th><Th>Impact</Th><Th>Validated</Th><Th>Status</Th><Th /></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((a) => (
                  <tr key={a.id}>
                    <Td className="max-w-md whitespace-pre-wrap">{a.statement}{a.linked_entity_type && <span className="mt-1 block text-xs text-slate-500">Linked: {label(a.linked_entity_type)}</span>}</Td>
                    <Td>{label(a.category)}</Td><Td>{label(a.impact_level)}</Td>
                    <Td>{a.validated ? <Badge tone="green">Validated</Badge> : <Badge>Unvalidated</Badge>}</Td>
                    <Td><ItemStatusBadge status={a.status} source={a.source_type} /></Td>
                    <Td><RowActions readOnly={readOnly} name="assumption" onEdit={() => setEditing(a)} onDelete={() => setDeleting(a)} /></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      </Card>
      {editing && <AssumptionModal caseId={caseId} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {deleting && <DeleteItemDialog name={deleting.statement.slice(0, 60)} loading={m.remove.isPending} error={m.remove.error}
        onClose={() => { setDeleting(null); m.remove.reset(); }} onConfirm={() => m.remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })} />}
    </div>
  );
}

export function AssumptionModal({ caseId, item, onClose, offerAccept }: { caseId: string; item: Assumption | null; onClose: () => void; offerAccept?: boolean }) {
  const m = useItemMutations<Assumption>(caseId, "assumptions");
  const mut = item ? m.update : m.create;
  const costs = useCosts(caseId), benefits = useBenefits(caseId), inputs = useInputs(caseId);
  const [f, setF] = useState<AssumptionForm>(item ? assumptionFormFromItem(item) : emptyAssumptionForm());
  const set = (k: keyof AssumptionForm) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const err = mut.error instanceof ApiError ? mut.error : null;
  const targets = f.linked_entity_type === "cost_item" ? (costs.data ?? []).map((c) => ({ value: c.id, label: c.name }))
    : f.linked_entity_type === "benefit_item" ? (benefits.data ?? []).map((b) => ({ value: b.id, label: b.name }))
    : f.linked_entity_type === "case_input" ? (inputs.data ?? []).map((i) => ({ value: i.id, label: i.label }))
    : [];
  const submit = () => {
    const body = assumptionPayload(f);
    if (item) m.update.mutate({ id: item.id, body }, { onSuccess: onClose });
    else m.create.mutate(body, { onSuccess: onClose });
  };
  return (
    <Modal title={item ? "Edit assumption" : "Add assumption"} onClose={onClose}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <TextArea label="Statement" required value={f.statement} onChange={set("statement")} error={err?.fieldError("statement")} />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label="Category" placeholder="Not set" options={ASSUMPTION_CATEGORIES} value={f.category} onChange={set("category")} error={err?.fieldError("category")} />
          <SelectField label="Impact" placeholder="Not set" options={IMPACT_LEVELS} value={f.impact_level} onChange={set("impact_level")} error={err?.fieldError("impact_level")} />
          <SelectField label="Linked to" placeholder="Nothing" options={LINKED_ENTITY_TYPES.filter((t) => t !== "scenario")} value={f.linked_entity_type}
            onChange={(e) => setF({ ...f, linked_entity_type: e.target.value, linked_entity_id: "" })} />
          {f.linked_entity_type && <SelectField label="Linked item" placeholder="Select an item" options={targets} value={f.linked_entity_id} onChange={set("linked_entity_id")} error={err?.fieldError("linked_entity_id")} />}
        </div>
        <CheckboxField label="Validated" hint="Mark once the assumption has been confirmed with evidence or an owner." checked={f.validated} onChange={(e) => setF({ ...f, validated: e.target.checked })} />
        <MutationError error={mut.error} />
        <MutationError error={m.review.error} />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" loading={mut.isPending} disabled={!f.statement.trim()}>Save</Button>{offerAccept && item && <Button loading={m.review.isPending} disabled={!f.statement.trim() || mut.isPending} onClick={() => m.update.mutate({ id: item.id, body: assumptionPayload(f) }, { onSuccess: () => m.review.mutate([{ id: item.id, status: "accepted" }], { onSuccess: onClose }) })}>Save and accept</Button>}</div>
      </form>
    </Modal>
  );
}
