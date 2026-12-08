import { useState } from "react";
import { Plus } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { DeleteItemDialog, InputsPanel, ItemStatusBadge, RowActions, useVolumeKeys } from "../components/items";
import { Button, Card, EmptyState, ErrorState, LoadingBlock, Modal, MutationError, PageHeader, SelectField, Table, Td, TextArea, TextField, Th } from "../components/ui";
import { ApiError } from "../lib/api";
import { costFormFromItem, costPayload, emptyCostForm, type CostForm } from "../lib/payloads";
import { useCosts, useItemMutations } from "../lib/queries";
import { label, money, number, percent } from "../lib/format";
import { CONFIDENCES, COST_CATEGORIES, COST_METHODS, COST_TYPES, EVIDENCE_TYPES, FREQUENCIES, type CostItem } from "../lib/types";

export function Costs() {
  return (
    <div>
      <PageHeader title="Cost Modelling" subtitle="Fixed and variable, one-time and recurring costs." />
      <CaseGate>{(c, readOnly) => <CostsBody caseId={c.id} currency={c.currency} readOnly={readOnly} />}</CaseGate>
    </div>
  );
}

function amountText(c: CostItem, currency: string) {
  if (c.cost_method === "fixed") return money(c.amount, currency);
  const unit = money(c.unit_cost, currency);
  const vol = c.cost_type === "recurring" ? (c.volume_input_key ? `input ${c.volume_input_key}` : `${number(c.volume_per_month)}/month`) : `qty ${number(c.quantity)}`;
  return `${unit} × ${vol}`;
}

export function CostsBody({ caseId, currency, readOnly }: { caseId: string; currency: string; readOnly: boolean }) {
  const q = useCosts(caseId);
  const m = useItemMutations<CostItem>(caseId, "cost-items");
  const [editing, setEditing] = useState<CostItem | "new" | null>(null);
  const [deleting, setDeleting] = useState<CostItem | null>(null);
  return (
    <div className="space-y-6">
      <Card title="Cost items" actions={!readOnly && <Button onClick={() => setEditing("new")}><Plus className="h-4 w-4" />Add cost</Button>}>
        {q.isLoading ? <LoadingBlock text="Loading costs…" /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load costs" />
          : q.data!.length === 0 ? <EmptyState title="No costs yet" description="Add licence, infrastructure, development or other costs." action={!readOnly ? <Button onClick={() => setEditing("new")}>Add cost</Button> : undefined} />
          : (
            <Table caption="Cost items">
              <thead><tr><Th>Name</Th><Th>Type</Th><Th>Method</Th><Th>Category</Th><Th>Amount</Th><Th>Timing</Th><Th>Status</Th><Th /></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {q.data!.map((c) => (
                  <tr key={c.id}>
                    <Td className="font-medium">{c.name}</Td><Td>{label(c.cost_type)}</Td><Td>{label(c.cost_method)}</Td><Td>{label(c.category)}</Td>
                    <Td>{amountText(c, currency)}</Td>
                    <Td className="whitespace-nowrap">{c.cost_type === "one_time" ? `Month ${c.start_month}` : `${label(c.frequency)}, from month ${c.start_month}${c.end_month !== null ? ` to ${c.end_month}` : ""}${c.annual_escalation_rate !== "0" && Number(c.annual_escalation_rate) !== 0 ? `, +${percent(c.annual_escalation_rate)}/yr` : ""}`}</Td>
                    <Td><ItemStatusBadge status={c.status} source={c.source_type} /></Td>
                    <Td><RowActions readOnly={readOnly} name={c.name} onEdit={() => setEditing(c)} onDelete={() => setDeleting(c)} /></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        <p className="mt-3 text-xs text-slate-500">Totals, ROI and NPV are calculated by the backend and shown on Financial Analysis when that API is available.</p>
      </Card>
      <InputsPanel caseId={caseId} readOnly={readOnly} />
      {editing && <CostModal caseId={caseId} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {deleting && <DeleteItemDialog name={deleting.name} loading={m.remove.isPending} error={m.remove.error}
        onClose={() => { setDeleting(null); m.remove.reset(); }} onConfirm={() => m.remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })} />}
    </div>
  );
}

export function CostModal({ caseId, item, onClose, offerAccept }: { caseId: string; item: CostItem | null; onClose: () => void; offerAccept?: boolean }) {
  const m = useItemMutations<CostItem>(caseId, "cost-items");
  const mut = item ? m.update : m.create;
  const volumeKeys = useVolumeKeys(caseId);
  const [f, setF] = useState<CostForm>(item ? costFormFromItem(item) : emptyCostForm());
  const set = (k: keyof CostForm) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const err = mut.error instanceof ApiError ? mut.error : null;
  const recurring = f.cost_type === "recurring";
  const variable = f.cost_method === "volume_x_unit";
  const submit = () => {
    const body = costPayload(f);
    if (item) m.update.mutate({ id: item.id, body }, { onSuccess: onClose });
    else m.create.mutate(body, { onSuccess: onClose });
  };
  return (
    <Modal title={item ? "Edit cost" : "Add cost"} onClose={onClose} wide>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Name" required value={f.name} onChange={set("name")} error={err?.fieldError("name")} />
          <SelectField label="Category" options={COST_CATEGORIES} value={f.category} onChange={set("category")} error={err?.fieldError("category")} />
          <SelectField label="Cost type" options={COST_TYPES} value={f.cost_type} onChange={set("cost_type")} />
          <SelectField label="Cost method" options={COST_METHODS} value={f.cost_method} onChange={set("cost_method")} hint="Fixed: a set amount. Variable: unit cost × volume." />
          {!variable && <TextField label={recurring ? "Amount per period" : "Amount"} required inputMode="decimal" value={f.amount} onChange={set("amount")} error={err?.fieldError("amount")} />}
          {variable && <TextField label="Unit cost" required inputMode="decimal" value={f.unit_cost} onChange={set("unit_cost")} error={err?.fieldError("unit_cost")} />}
          {variable && <TextField label="Unit label" value={f.unit_label} onChange={set("unit_label")} placeholder="e.g. per invoice" error={err?.fieldError("unit_label")} />}
          {variable && recurring && <SelectField label="Volume source" options={[{ value: "input", label: "Case input" }, { value: "direct", label: "Enter monthly volume" }]} value={f.driver} onChange={(e) => setF({ ...f, driver: e.target.value as "input" | "direct" })} />}
          {variable && recurring && f.driver === "input" && <SelectField label="Volume input" required placeholder="Select an input" options={volumeKeys} value={f.volume_input_key} onChange={set("volume_input_key")} error={err?.fieldError("volume_input_key") ?? err?.fieldError("volume_per_month")} hint={volumeKeys.length === 0 ? "Add a numeric case input below first." : undefined} />}
          {variable && recurring && f.driver === "direct" && <TextField label="Volume per month" required inputMode="decimal" value={f.volume_per_month} onChange={set("volume_per_month")} error={err?.fieldError("volume_per_month")} />}
          {variable && recurring && <TextField label="Volume ramp (months)" type="number" min={0} value={f.volume_ramp_months} onChange={set("volume_ramp_months")} error={err?.fieldError("volume_ramp_months")} />}
          {variable && !recurring && <TextField label="Quantity" required inputMode="decimal" value={f.quantity} onChange={set("quantity")} error={err?.fieldError("quantity")} />}
          {recurring && !variable && <SelectField label="Frequency" options={FREQUENCIES} value={f.frequency} onChange={set("frequency")} error={err?.fieldError("frequency")} />}
          <TextField label={recurring ? "Start month" : "Month incurred"} type="number" min={0} value={f.start_month} onChange={set("start_month")} error={err?.fieldError("start_month")} />
          {recurring && <TextField label="End month" type="number" min={0} value={f.end_month} onChange={set("end_month")} hint="Empty = until the end of the horizon" error={err?.fieldError("end_month")} />}
          {recurring && <TextField label="Annual escalation (%)" inputMode="decimal" value={f.escalationPct} onChange={set("escalationPct")} error={err?.fieldError("annual_escalation_rate")} />}
          <SelectField label="Confidence" placeholder="Not set" options={CONFIDENCES} value={f.confidence} onChange={set("confidence")} />
          <SelectField label="Evidence" options={EVIDENCE_TYPES} value={f.evidence_type} onChange={set("evidence_type")} />
          <TextField label="Document reference" value={f.docRef} onChange={set("docRef")} hint="Optional source document or quote reference" />
        </div>
        <TextArea label="Rationale" value={f.rationale} onChange={set("rationale")} />
        <MutationError error={mut.error} />
        <MutationError error={m.review.error} />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" loading={mut.isPending} disabled={!f.name.trim()}>Save</Button>{offerAccept && item && <Button loading={m.review.isPending} disabled={!f.name.trim() || mut.isPending} onClick={() => m.update.mutate({ id: item.id, body: costPayload(f) }, { onSuccess: () => m.review.mutate([{ id: item.id, status: "accepted" }], { onSuccess: onClose }) })}>Save and accept</Button>}</div>
      </form>
    </Modal>
  );
}
