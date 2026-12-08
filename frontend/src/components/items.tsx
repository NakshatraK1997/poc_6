import { useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { ApiError } from "../lib/api";
import { emptyInputForm, inputFormFromItem, inputPayload, type InputForm } from "../lib/payloads";
import { useInputs, useItemMutations } from "../lib/queries";
import { number, label } from "../lib/format";
import { INPUT_CATEGORIES, type CaseInput, type ItemStatus } from "../lib/types";
import { Badge, Button, Card, ConfirmDialog, EmptyState, ErrorState, LoadingBlock, Modal, MutationError, SelectField, Table, Td, TextArea, TextField, Th } from "./ui";

export function ItemStatusBadge({ status, source }: { status: ItemStatus; source: string }) {
  return (
    <span className="inline-flex gap-1">
      <Badge tone={status === "accepted" ? "green" : status === "proposed" ? "amber" : "red"}>{label(status)}</Badge>
      {source !== "user" && <Badge tone="indigo">{label(source)}</Badge>}
    </span>
  );
}

export function RowActions({ readOnly, onEdit, onDelete, name }: { readOnly: boolean; onEdit: () => void; onDelete: () => void; name: string }) {
  if (readOnly) return null;
  return (
    <div className="flex justify-end gap-1">
      <button aria-label={`Edit ${name}`} onClick={onEdit} className="rounded p-1.5 text-slate-500 hover:bg-slate-100"><Pencil className="h-4 w-4" /></button>
      <button aria-label={`Delete ${name}`} onClick={onDelete} className="rounded p-1.5 text-red-500 hover:bg-red-50"><Trash2 className="h-4 w-4" /></button>
    </div>
  );
}

export function DeleteItemDialog({ name, loading, error, onConfirm, onClose }: { name: string; loading: boolean; error: unknown; onConfirm: () => void; onClose: () => void }) {
  return <ConfirmDialog title="Delete item" confirmLabel="Delete" loading={loading} error={error} message={<>Delete “{name}”? This cannot be undone.</>} onConfirm={onConfirm} onClose={onClose} />;
}

/** Volume drivers: case inputs that variable costs/benefits reference through volume_input_key. */
export function InputsPanel({ caseId, readOnly, title = "Case inputs (volume drivers)", hint, exclude }: { caseId: string; readOnly: boolean; title?: string; hint?: string; exclude?: RegExp }) {
  const q = useInputs(caseId);
  const rows = (q.data ?? []).filter((i) => !exclude?.test(i.key));
  const m = useItemMutations<CaseInput>(caseId, "inputs");
  const [editing, setEditing] = useState<CaseInput | "new" | null>(null);
  const [deleting, setDeleting] = useState<CaseInput | null>(null);
  return (
    <Card title={title} actions={!readOnly && <Button variant="secondary" onClick={() => setEditing("new")}><Plus className="h-4 w-4" />Add input</Button>}>
      {hint && <p className="mb-3 text-sm text-slate-600">{hint}</p>}
      {q.isLoading ? <LoadingBlock text="Loading inputs…" /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load inputs" />
        : rows.length === 0 ? <EmptyState title="No inputs yet" description="Add a volume input (for example invoices per month) that variable costs and benefits can reference." />
        : (
          <Table caption="Case inputs">
            <thead><tr><Th>Key</Th><Th>Label</Th><Th>Category</Th><Th>Value</Th><Th /></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((i) => (
                <tr key={i.id}>
                  <Td><code className="text-xs">{i.key}</code></Td><Td>{i.label}</Td><Td>{label(i.category)}</Td>
                  <Td>{i.value_numeric !== null ? `${number(i.value_numeric)} ${i.unit ?? ""}` : i.value_text ?? "—"}</Td>
                  <Td><RowActions readOnly={readOnly} name={i.label} onEdit={() => setEditing(i)} onDelete={() => setDeleting(i)} /></Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      {editing && <InputModal caseId={caseId} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {deleting && <DeleteItemDialog name={deleting.label} loading={m.remove.isPending} error={m.remove.error}
        onClose={() => { setDeleting(null); m.remove.reset(); }} onConfirm={() => m.remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })} />}
    </Card>
  );
}

function InputModal({ caseId, item, onClose }: { caseId: string; item: CaseInput | null; onClose: () => void }) {
  const m = useItemMutations<CaseInput>(caseId, "inputs");
  const mut = item ? m.update : m.create;
  const [f, setF] = useState<InputForm>(item ? inputFormFromItem(item) : emptyInputForm());
  const set = (k: keyof InputForm) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const err = mut.error instanceof ApiError ? mut.error : null;
  const submit = () => {
    const body = inputPayload(f);
    if (item) m.update.mutate({ id: item.id, body }, { onSuccess: onClose });
    else m.create.mutate(body, { onSuccess: onClose });
  };
  return (
    <Modal title={item ? "Edit input" : "Add input"} onClose={onClose}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label="Category" options={INPUT_CATEGORIES} value={f.category} onChange={set("category")} error={err?.fieldError("category")} />
          <TextField label="Key" required value={f.key} onChange={set("key")} hint="lowercase, digits, underscores" error={err?.fieldError("key")} />
          <TextField label="Label" required value={f.label} onChange={set("label")} error={err?.fieldError("label")} />
          <TextField label="Numeric value" inputMode="decimal" value={f.value_numeric} onChange={set("value_numeric")} error={err?.fieldError("value_numeric")} />
          <TextField label="Unit" value={f.unit} onChange={set("unit")} error={err?.fieldError("unit")} />
          <TextField label="Text value" value={f.value_text} onChange={set("value_text")} error={err?.fieldError("value_text")} />
        </div>
        <TextArea label="Notes" value={f.notes} onChange={set("notes")} />
        <MutationError error={mut.error} />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" loading={mut.isPending} disabled={!f.key.trim() || !f.label.trim()}>Save</Button></div>
      </form>
    </Modal>
  );
}

/** Select of volume inputs for the "volume driver" field of cost/benefit forms. */
export function useVolumeKeys(caseId: string) {
  const q = useInputs(caseId);
  return (q.data ?? []).filter((i) => i.value_numeric !== null).map((i) => ({ value: i.key, label: `${i.label} (${i.key})` }));
}
