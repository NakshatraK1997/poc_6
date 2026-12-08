import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Archive, ArrowLeft, Pencil, Trash2 } from "lucide-react";
import { useArchiveCase, useCase, useDeleteCase, usePatchCase } from "../lib/queries";
import { getSelectedCaseId, setSelectedCaseId } from "../lib/settings";
import { fractionToPercent, percentToFraction } from "../lib/payloads";
import { ApiError } from "../lib/api";
import { dateTime, label, percent } from "../lib/format";
import type { CaseDetail } from "../lib/types";
import { CASE_MODES } from "../lib/types";
import { Button, Card, ConfirmDialog, EmptyState, ErrorState, LoadingBlock, MutationError, PageHeader, SelectField, StatusBadge, SuccessNote, TextArea, TextField } from "../components/ui";

const Row = ({ k, v }: { k: string; v: React.ReactNode }) => (
  <div className="py-2 sm:grid sm:grid-cols-3 sm:gap-4"><dt className="text-sm text-slate-500">{k}</dt><dd className="mt-1 text-sm text-slate-900 sm:col-span-2 sm:mt-0 whitespace-pre-wrap">{v || "—"}</dd></div>
);

export function CaseDetailPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const q = useCase(id);
  const [editing, setEditing] = useState(false);
  const [confirm, setConfirm] = useState<"archive" | "delete" | null>(null);
  const archive = useArchiveCase();
  const del = useDeleteCase();

  if (q.isLoading) return <LoadingBlock text="Loading business case…" />;
  if (q.isError) {
    if ((q.error as { status?: number }).status === 404) return <EmptyState title="Business case not found" action={<Link to="/cases"><Button>Back to cases</Button></Link>} />;
    return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the business case" />;
  }
  const c = q.data!;
  const archived = c.status === "archived";
  const locked = archived || c.status === "in_review" || c.status === "approved";
  const leave = () => { if (getSelectedCaseId() === c.id) setSelectedCaseId(""); nav("/cases"); };

  return (
    <div>
      <Link to={`/cases/${c.id}`} className="mb-3 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-700"><ArrowLeft className="h-4 w-4" />Back to the workflow</Link>
      <PageHeader title={c.title} subtitle={<span className="inline-flex items-center gap-2"><StatusBadge status={c.status} /> {label(c.mode)} · revision {c.revision}</span>}
        actions={<>
          <Button variant="secondary" disabled={locked} onClick={() => setEditing(true)}><Pencil className="h-4 w-4" />Edit</Button>
          <Button variant="secondary" disabled={archived} onClick={() => setConfirm("archive")}><Archive className="h-4 w-4" />Archive</Button>
          <Button variant="danger" onClick={() => setConfirm("delete")}><Trash2 className="h-4 w-4" />Delete</Button>
        </>} />
      {locked && <p role="status" className="mb-4 rounded-lg bg-slate-100 px-4 py-2.5 text-sm text-slate-700">This case is {label(c.status).toLowerCase()} and cannot be edited.</p>}
      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {([["Inputs", c.counts.inputs], ["Cost items", c.counts.costs], ["Benefit items", c.counts.benefits], ["Assumptions", c.counts.assumptions]] as const).map(([k, v]) => (
          <div key={k} className="rounded-xl border border-slate-200 bg-white p-4"><p className="text-xs text-slate-500">{k}</p><p className="text-2xl font-semibold">{v}</p></div>
        ))}
      </div>
      {editing ? <EditForm c={c} onDone={() => setEditing(false)} /> : (
        <Card title="Details">
          <dl className="divide-y divide-slate-100">
            <Row k="Company" v={c.company_name} /><Row k="Industry" v={c.industry} /><Row k="Use case" v={c.use_case_title} />
            <Row k="Description" v={c.use_case_description} /><Row k="Scope" v={c.scope_summary} /><Row k="Out of scope" v={c.out_of_scope} />
            <Row k="Currency" v={c.currency} /><Row k="Horizon" v={`${c.horizon_months} months`} />
            <Row k="Discount rate" v={c.discount_rate_annual === null ? "Backend default" : `${percent(c.discount_rate_annual)} per year`} />
            <Row k="Created" v={`${dateTime(c.created_at)}${c.created_by ? ` by ${c.created_by}` : ""}`} />
            <Row k="Updated" v={`${dateTime(c.updated_at)}${c.updated_by ? ` by ${c.updated_by}` : ""}`} />
          </dl>
        </Card>
      )}
      {confirm === "archive" && (
        <ConfirmDialog title="Archive business case" danger={false} confirmLabel="Archive" loading={archive.isPending} error={archive.error}
          message={<>Archive “{c.title}”? It becomes read-only but is kept.</>}
          onClose={() => { setConfirm(null); archive.reset(); }} onConfirm={() => archive.mutate(c.id, { onSuccess: () => setConfirm(null) })} />
      )}
      {confirm === "delete" && (
        <ConfirmDialog title="Delete business case" confirmLabel="Delete permanently" loading={del.isPending} error={del.error}
          message={<>Permanently delete “{c.title}” and all its inputs, costs, benefits and assumptions? This cannot be undone. To keep it, archive instead.</>}
          onClose={() => { setConfirm(null); del.reset(); }} onConfirm={() => del.mutate(c.id, { onSuccess: leave })} />
      )}
    </div>
  );
}

function EditForm({ c, onDone }: { c: CaseDetail; onDone: () => void }) {
  const patch = usePatchCase(c.id);
  const [f, setF] = useState({
    title: c.title, mode: c.mode, currency: c.currency, horizon: String(c.horizon_months),
    discountPct: c.discount_rate_annual === null ? "" : fractionToPercent(c.discount_rate_annual),
    company: c.company_name ?? "", industry: c.industry ?? "", useCase: c.use_case_title ?? "", description: c.use_case_description ?? "",
    scope: c.scope_summary ?? "", outOfScope: c.out_of_scope ?? "",
  });
  const [done, setDone] = useState(false);
  useEffect(() => { patch.reset(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const err = patch.error instanceof ApiError ? patch.error : null;
  const nul = (v: string) => (v.trim() ? v.trim() : null);
  const submit = () => patch.mutate({
    title: f.title.trim(), mode: f.mode, currency: f.currency.trim().toUpperCase(), horizon_months: Number.parseInt(f.horizon, 10),
    discount_rate_annual: f.discountPct.trim() ? percentToFraction(f.discountPct) : null,
    company_name: nul(f.company), industry: nul(f.industry), use_case_title: nul(f.useCase), use_case_description: nul(f.description),
    scope_summary: nul(f.scope), out_of_scope: nul(f.outOfScope),
  }, { onSuccess: () => { setDone(true); onDone(); } });
  return (
    <Card title="Edit details">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Title" required value={f.title} onChange={set("title")} error={err?.fieldError("title")} />
          <SelectField label="Mode" options={CASE_MODES} value={f.mode} onChange={set("mode")} error={err?.fieldError("mode")} />
          <TextField label="Currency" maxLength={3} value={f.currency} onChange={set("currency")} error={err?.fieldError("currency")} />
          <TextField label="Horizon (months)" type="number" min={12} max={60} value={f.horizon} onChange={set("horizon")} error={err?.fieldError("horizon_months")} />
          <TextField label="Discount rate (% per year)" inputMode="decimal" value={f.discountPct} onChange={set("discountPct")} error={err?.fieldError("discount_rate_annual")} />
          <TextField label="Company" value={f.company} onChange={set("company")} />
          <TextField label="Industry" value={f.industry} onChange={set("industry")} />
          <TextField label="Use case" value={f.useCase} onChange={set("useCase")} />
        </div>
        <TextArea label="Use case description" value={f.description} onChange={set("description")} />
        <TextArea label="Scope summary" value={f.scope} onChange={set("scope")} />
        <TextArea label="Out of scope" value={f.outOfScope} onChange={set("outOfScope")} />
        <MutationError error={patch.error} onReload={() => patch.reset()} />
        {done && <SuccessNote>Saved.</SuccessNote>}
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onDone}>Cancel</Button><Button type="submit" loading={patch.isPending} disabled={!f.title.trim()}>Save changes</Button></div>
      </form>
    </Card>
  );
}
