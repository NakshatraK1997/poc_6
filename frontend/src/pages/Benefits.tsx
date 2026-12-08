import { useState } from "react";
import { Plus } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { DeleteItemDialog, InputsPanel, ItemStatusBadge, RowActions, useVolumeKeys } from "../components/items";
import { Badge, Button, Card, CheckboxField, EmptyState, ErrorState, LoadingBlock, Modal, MutationError, PageHeader, SelectField, Table, Td, TextArea, TextField, Th } from "../components/ui";
import { ApiError } from "../lib/api";
import { benefitFormFromItem, benefitPayload, emptyBenefitForm, type BenefitForm } from "../lib/payloads";
import { useBenefits, useItemMutations } from "../lib/queries";
import { label, money, number, percent } from "../lib/format";
import { BENEFIT_TYPES, CALC_METHODS, CONFIDENCES, EVIDENCE_TYPES, type BenefitItem } from "../lib/types";

export function Benefits() {
  return (
    <div>
      <PageHeader title="Benefit Modelling" subtitle="Productivity and financial benefits." />
      <CaseGate>{(c, readOnly) => <BenefitsBody caseId={c.id} currency={c.currency} readOnly={readOnly} />}</CaseGate>
    </div>
  );
}

function basis(b: BenefitItem, currency: string) {
  if (b.calc_method === "fixed_monthly") return `${money(b.fixed_monthly_amount, currency)} / month`;
  const vol = b.volume_input_key ? `input ${b.volume_input_key}` : `${number(b.volume_per_month)}/month`;
  return `${vol} × ${number(b.quantity_saved_per_unit)} × ${money(b.value_per_unit, currency)}`;
}

export function BenefitsBody({ caseId, currency, readOnly }: { caseId: string; currency: string; readOnly: boolean }) {
  const q = useBenefits(caseId);
  const m = useItemMutations<BenefitItem>(caseId, "benefit-items");
  const [editing, setEditing] = useState<BenefitItem | "new" | null>(null);
  const [deleting, setDeleting] = useState<BenefitItem | null>(null);
  return (
    <div className="space-y-6">
      <Card title="Benefit items" actions={!readOnly && <Button onClick={() => setEditing("new")}><Plus className="h-4 w-4" />Add benefit</Button>}>
        {q.isLoading ? <LoadingBlock text="Loading benefits…" /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load benefits" />
          : q.data!.length === 0 ? <EmptyState title="No benefits yet" description="Add time savings, cost reductions or other benefits." action={!readOnly ? <Button onClick={() => setEditing("new")}>Add benefit</Button> : undefined} />
          : (
            <Table caption="Benefit items">
              <thead><tr><Th>Name</Th><Th>Type</Th><Th>Method</Th><Th>Basis</Th><Th>Realisation</Th><Th>ROI</Th><Th>Status</Th><Th /></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {q.data!.map((b) => (
                  <tr key={b.id}>
                    <Td className="font-medium">{b.name}</Td><Td>{label(b.benefit_type)}</Td><Td>{label(b.calc_method)}</Td><Td>{basis(b, currency)}</Td>
                    <Td>{percent(b.realisation_rate)}</Td><Td>{b.include_in_roi ? <Badge tone="green">Included</Badge> : <Badge>Excluded</Badge>}</Td>
                    <Td><ItemStatusBadge status={b.status} source={b.source_type} /></Td>
                    <Td><RowActions readOnly={readOnly} name={b.name} onEdit={() => setEditing(b)} onDelete={() => setDeleting(b)} /></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        <p className="mt-3 text-xs text-slate-500">Monetary totals are calculated by the backend and shown on Financial Analysis when that API is available.</p>
      </Card>
      <InputsPanel caseId={caseId} readOnly={readOnly} />
      {editing && <BenefitModal caseId={caseId} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {deleting && <DeleteItemDialog name={deleting.name} loading={m.remove.isPending} error={m.remove.error}
        onClose={() => { setDeleting(null); m.remove.reset(); }} onConfirm={() => m.remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })} />}
    </div>
  );
}

export function BenefitModal({ caseId, item, onClose, offerAccept }: { caseId: string; item: BenefitItem | null; onClose: () => void; offerAccept?: boolean }) {
  const m = useItemMutations<BenefitItem>(caseId, "benefit-items");
  const mut = item ? m.update : m.create;
  const volumeKeys = useVolumeKeys(caseId);
  const [f, setF] = useState<BenefitForm>(item ? benefitFormFromItem(item) : emptyBenefitForm());
  const set = (k: keyof BenefitForm) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const err = mut.error instanceof ApiError ? mut.error : null;
  const fixed = f.calc_method === "fixed_monthly";
  const submit = () => {
    const body = benefitPayload(f);
    if (item) m.update.mutate({ id: item.id, body }, { onSuccess: onClose });
    else m.create.mutate(body, { onSuccess: onClose });
  };
  return (
    <Modal title={item ? "Edit benefit" : "Add benefit"} onClose={onClose} wide>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Name" required value={f.name} onChange={set("name")} error={err?.fieldError("name")} />
          <SelectField label="Benefit type" options={BENEFIT_TYPES} value={f.benefit_type} onChange={set("benefit_type")} />
          <SelectField label="Calculation method" options={CALC_METHODS} value={f.calc_method} onChange={set("calc_method")}
            hint="Time × rate and unit saving use a monthly volume; fixed monthly is a flat amount." />
          {fixed && <TextField label="Fixed monthly amount" required inputMode="decimal" value={f.fixed_monthly_amount} onChange={set("fixed_monthly_amount")} error={err?.fieldError("fixed_monthly_amount")} />}
          {!fixed && <SelectField label="Volume source" options={[{ value: "input", label: "Case input" }, { value: "direct", label: "Enter monthly volume" }]} value={f.driver} onChange={(e) => setF({ ...f, driver: e.target.value as "input" | "direct" })} />}
          {!fixed && f.driver === "input" && <SelectField label="Volume input" required placeholder="Select an input" options={volumeKeys} value={f.volume_input_key} onChange={set("volume_input_key")} error={err?.fieldError("volume_input_key") ?? err?.fieldError("volume_per_month")} hint={volumeKeys.length === 0 ? "Add a numeric case input below first." : undefined} />}
          {!fixed && f.driver === "direct" && <TextField label="Volume per month" required inputMode="decimal" value={f.volume_per_month} onChange={set("volume_per_month")} error={err?.fieldError("volume_per_month")} />}
          {!fixed && <TextField label={f.calc_method === "time_x_rate" ? "Hours saved per unit" : "Quantity saved per unit"} required inputMode="decimal" value={f.quantity_saved_per_unit} onChange={set("quantity_saved_per_unit")} error={err?.fieldError("quantity_saved_per_unit")} />}
          {!fixed && <TextField label={f.calc_method === "time_x_rate" ? "Hourly rate" : "Value per unit"} required inputMode="decimal" value={f.value_per_unit} onChange={set("value_per_unit")} error={err?.fieldError("value_per_unit")} />}
          <TextField label="Realisation (%)" inputMode="decimal" value={f.realisationPct} onChange={set("realisationPct")} hint="Share of the benefit actually realised" error={err?.fieldError("realisation_rate")} />
          <TextField label="Ramp-up (months)" type="number" min={0} value={f.ramp_months} onChange={set("ramp_months")} error={err?.fieldError("ramp_months")} />
          <TextField label="Start month" type="number" min={0} value={f.start_month} onChange={set("start_month")} error={err?.fieldError("start_month")} />
          <TextField label="End month" type="number" min={0} value={f.end_month} onChange={set("end_month")} hint="Empty = until the end of the horizon" error={err?.fieldError("end_month")} />
          <SelectField label="Confidence" placeholder="Not set" options={CONFIDENCES} value={f.confidence} onChange={set("confidence")} />
          <SelectField label="Evidence" options={EVIDENCE_TYPES} value={f.evidence_type} onChange={set("evidence_type")} />
          <TextField label="Document reference" value={f.docRef} onChange={set("docRef")} />
        </div>
        <CheckboxField label="Include in ROI" hint="Excluded benefits are shown but not counted in ROI." checked={f.include_in_roi} onChange={(e) => setF({ ...f, include_in_roi: e.target.checked })} />
        <TextArea label="Rationale" value={f.rationale} onChange={set("rationale")} />
        <MutationError error={mut.error} />
        <MutationError error={m.review.error} />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" loading={mut.isPending} disabled={!f.name.trim()}>Save</Button>{offerAccept && item && <Button loading={m.review.isPending} disabled={!f.name.trim() || mut.isPending} onClick={() => m.update.mutate({ id: item.id, body: benefitPayload(f) }, { onSuccess: () => m.review.mutate([{ id: item.id, status: "accepted" }], { onSuccess: onClose }) })}>Save and accept</Button>}</div>
      </form>
    </Modal>
  );
}
