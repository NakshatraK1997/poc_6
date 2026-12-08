import { useState } from "react";
import { ArrowRight, CheckCircle2 } from "lucide-react";
import { InputsPanel } from "../../components/items";
import { Badge, Button, Card, LoadingBlock, ErrorState, MutationError, SuccessNote, TextArea } from "../../components/ui";
import { useInputs, useItemMutations } from "../../lib/queries";
import { NARRATIVE_FIELDS, narrativeOf, narrativeState, type NarrativeKey } from "../../lib/stages";
import type { CaseDetail, CaseInput } from "../../lib/types";

const CATEGORY: Record<NarrativeKey, string> = {
  business_problem: "scope", current_process: "process", challenges: "process", proposed_solution: "scope", expected_improvements: "scope", available_metrics: "process",
};

function provenance(row: CaseInput | undefined) {
  if (!row) return null;
  if (row.source_type === "user") return <Badge tone="blue">Entered by you</Badge>;
  if (row.user_edited) return <Badge tone="blue">Edited by you</Badge>;
  return <Badge tone="amber">Extracted from document · needs your check</Badge>;
}

/** Stage 2. Editable review of the extracted narrative. Nothing reaches the agents until the user confirms it here. */
export function StageReview({ c, readOnly, onNext }: { c: CaseDetail; readOnly: boolean; onNext: () => void }) {
  const q = useInputs(c.id);
  if (q.isLoading) return <LoadingBlock text="Loading the extracted information…" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the extracted information" />;
  const rows = q.data ?? [];
  // key by what is stored so the form re-initialises after a new extraction
  const sig = NARRATIVE_FIELDS.map((f) => { const r = narrativeOf(rows)[f.key]; return `${r?.id ?? ""}:${r?.status ?? ""}:${r?.revision ?? ""}`; }).join("|");
  return <ReviewForm key={sig} c={c} rows={rows} readOnly={readOnly} onNext={onNext} />;
}

function ReviewForm({ c, rows, readOnly, onNext }: { c: CaseDetail; rows: CaseInput[]; readOnly: boolean; onNext: () => void }) {
  const m = useItemMutations<CaseInput>(c.id, "inputs");
  const existing = narrativeOf(rows);
  const state = narrativeState(rows);
  const initial = (k: NarrativeKey) => existing[k]?.value_text ?? (k === "business_problem" && !existing[k] ? c.use_case_description ?? "" : "");
  const [values, setValues] = useState<Record<NarrativeKey, string>>(() => Object.fromEntries(NARRATIVE_FIELDS.map((f) => [f.key, initial(f.key)])) as Record<NarrativeKey, string>);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);

  const missingRequired = NARRATIVE_FIELDS.filter((f) => f.required && !values[f.key].trim());
  const missingOptional = NARRATIVE_FIELDS.filter((f) => !f.required && !values[f.key].trim());

  const confirm = async () => {
    setBusy(true); setError(null); setDone(false);
    try {
      for (const f of NARRATIVE_FIELDS) {
        const text = values[f.key].trim();
        const row = existing[f.key];
        if (text && !row) await m.create.mutateAsync({ category: CATEGORY[f.key], key: `extract_${f.key}`, label: f.label, value_text: text });
        else if (text && row && (row.status !== "accepted" || row.value_text !== text)) await m.update.mutateAsync({ id: row.id, body: { status: "accepted", value_text: text } });
        else if (!text && row) await m.update.mutateAsync({ id: row.id, body: { status: "rejected" } });
      }
      setDone(true);
    } catch (e) { setError(e); } finally { setBusy(false); }
  };

  const nothing = rows.length === 0 && !c.use_case_description;
  return (
    <div className="space-y-6">
      {nothing && <p role="status" className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm text-slate-700">No document or description has been added yet. You can type the details below, or go back to stage 1.</p>}
      {state.pending > 0 && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">These details were pulled out of your document by AI. Check each one, correct it if needed, then confirm.</p>}
      <Card title="Check the information">
        <div className="space-y-5">
          {NARRATIVE_FIELDS.map((f) => {
            const row = existing[f.key];
            const empty = !values[f.key].trim();
            return (
              <div key={f.key} className={empty ? "rounded-lg border border-amber-300 bg-amber-50/50 p-3" : ""}>
                <TextArea label={f.label} required={f.required} rows={3} maxLength={4000} value={values[f.key]} disabled={readOnly || busy}
                  onChange={(e) => { setValues({ ...values, [f.key]: e.target.value }); setDone(false); }} hint={f.hint} />
                <p className="mt-1 flex flex-wrap items-center gap-2 text-xs">
                  {empty ? <span className="font-medium text-amber-800">{f.required ? "Missing: please provide this before you continue." : "Not found. Add it if you know it, or leave it blank; it will be treated as unknown."}</span> : provenance(row)}
                  {row?.source_refs?.[0]?.path && !empty && <span className="text-slate-500">Source: {row.source_refs[0].path}</span>}
                </p>
              </div>
            );
          })}
        </div>
        <p className="mt-4 text-xs text-slate-500">Figures in these fields are stated by the document or by you and are not verified. Nothing is invented for missing fields.</p>
      </Card>
      <InputsPanel caseId={c.id} readOnly={readOnly} exclude={/^(document|extract)_/} title="Key figures the AI needs"
        hint="Add the numbers you know, for example the monthly volume (use a unit such as invoices/month, category Volume) and hourly rate. Without a monthly volume the AI cannot size time-saving benefits, and it will not guess one." />
      <MutationError error={error} onReload={() => setError(null)} />
      {done && <SuccessNote>Confirmed. These details will be used by the AI analysis.{missingOptional.length > 0 && ` ${missingOptional.length} optional detail(s) are still unknown.`}</SuccessNote>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-500">{missingRequired.length > 0 ? `Still needed: ${missingRequired.map((f) => f.label).join(", ")}` : state.confirmed && !done ? "Already confirmed. Change a field and confirm again to update it." : ""}</p>
        <div className="flex gap-2">
          <Button loading={busy} disabled={readOnly || missingRequired.length > 0} onClick={confirm}><CheckCircle2 className="h-4 w-4" />Confirm information</Button>
          <Button variant="secondary" disabled={!(state.confirmed || done)} onClick={onNext}>Continue to AI analysis<ArrowRight className="h-4 w-4" /></Button>
        </div>
      </div>
    </div>
  );
}
