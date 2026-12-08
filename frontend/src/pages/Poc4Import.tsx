import { useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, Pencil, Plug, XCircle } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingBlock, Modal, MutationError, PageHeader, SuccessNote, Table, Td, TextField, Th } from "../components/ui";
import { ApiError } from "../lib/api";
import { dateTime, label } from "../lib/format";
import { useApplyImport, useCreateImport, useImport, useImports, useIntegrations, usePoc4Documents, usePoc4Preview, useReviewImportItem } from "../lib/queries";
import type { ApplyResult, ImportItem, Poc4Preview } from "../lib/types";

/** POC 4 (Process Reimagine Engine) import: preview, save a snapshot, review every item, apply. POC 4 itself is only ever read. */
export function Poc4Import() {
  return (
    <div>
      <PageHeader title="POC 4 Import" subtitle="Bring process details, bottlenecks, opportunities and simulation estimates from the Process Reimagine Engine into this case." />
      <CaseGate>{(c, readOnly) => <ImportBody caseId={c.id} readOnly={readOnly} />}</CaseGate>
    </div>
  );
}

export function ImportBody({ caseId, readOnly }: { caseId: string; readOnly: boolean }) {
  const [analysisId, setAnalysisId] = useState<string | null>(null);
  const [importId, setImportId] = useState<string | null>(null);
  const imports = useImports(caseId);
  return (
    <div className="space-y-6">
      <p role="note" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">
        POC 4 values are AI-generated estimates, not confirmed savings. Imported estimates become proposals that you review; nothing reaches the financial analysis until you accept it.
      </p>
      <Source readOnly={readOnly} caseId={caseId} analysisId={analysisId} onPick={setAnalysisId} onSaved={(id) => { setImportId(id); setAnalysisId(null); }} />
      <Card title="Imports for this case">
        {imports.isLoading ? <LoadingBlock text="Loading imports…" /> : imports.isError ? <ErrorState error={imports.error} onRetry={() => imports.refetch()} title="Could not load imports" />
          : imports.data!.items.length === 0 ? <EmptyState title="No imports yet" description="Choose a POC 4 analysis above, preview it, then save it as an import." />
          : (
            <Table caption="Imports">
              <thead><tr><Th>Imported</Th><Th>Analysis</Th><Th>Items</Th><Th>Status</Th><Th /></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {imports.data!.items.map((i) => (
                  <tr key={i.id}>
                    <Td>{dateTime(i.created_at)}</Td><Td className="font-mono text-xs">{i.source_ref.analysis_id}</Td><Td>{i.item_count}</Td>
                    <Td><Badge tone={i.status === "applied" ? "green" : "amber"}>{label(i.status)}</Badge>{i.source_stale && <Badge tone="red">POC 4 marked stale</Badge>}</Td>
                    <Td><Button variant="secondary" onClick={() => setImportId(i.id)}>{i.status === "imported" ? "Review" : "View"}</Button></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      </Card>
      {importId && <ReviewImport caseId={caseId} importId={importId} readOnly={readOnly} />}
    </div>
  );
}

function Source({ caseId, analysisId, onPick, onSaved, readOnly }: { caseId: string; analysisId: string | null; onPick: (id: string | null) => void; onSaved: (id: string) => void; readOnly: boolean }) {
  const integ = useIntegrations();
  const poc4 = integ.data?.items.find((i) => i.key === "poc4");
  const docs = usePoc4Documents(!!poc4?.configured && poc4.reachable);
  const preview = usePoc4Preview(analysisId);
  const create = useCreateImport(caseId);
  return (
    <Card title="POC 4 source">
      {integ.isLoading ? <LoadingBlock text="Checking POC 4…" /> : integ.isError ? <ErrorState error={integ.error} onRetry={() => integ.refetch()} title="Could not check the POC 4 connection" />
        : !poc4?.configured ? <EmptyState icon={<Plug className="h-8 w-8" />} title="POC 4 is not configured" description="Ask the administrator to set POC4_BASE_URL for the backend." />
        : !poc4.reachable ? <EmptyState icon={<Plug className="h-8 w-8" />} title="POC 4 is not reachable" description="The backend could not reach POC 4. Try again in a moment." action={<Button variant="secondary" onClick={() => integ.refetch()}>Check again</Button>} />
        : docs.isLoading ? <LoadingBlock text="Loading POC 4 documents…" /> : docs.isError ? <ErrorState error={docs.error} onRetry={() => docs.refetch()} title="Could not load POC 4 documents" />
        : docs.data!.items.length === 0 ? <EmptyState title="POC 4 has no documents" description="Upload and analyse a process document in POC 4 first." />
        : (
          <Table caption="POC 4 documents">
            <thead><tr><Th>Document</Th><Th>Analysis</Th><Th /></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {docs.data!.items.map((d) => (
                <tr key={d.document_id}>
                  <Td className="font-medium">{d.filename}</Td>
                  <Td>{d.analysis_id ? <Badge tone="green">Analysed</Badge> : <Badge>No analysis</Badge>}</Td>
                  <Td>{d.analysis_id && <Button variant="secondary" onClick={() => onPick(d.analysis_id)}>Preview</Button>}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      {analysisId && (
        <div className="mt-4 border-t border-slate-100 pt-4">
          {preview.isLoading ? <LoadingBlock text="Reading the POC 4 analysis…" /> : preview.isError ? <ErrorState error={preview.error} onRetry={() => preview.refetch()} title="Could not preview the POC 4 analysis" />
            : <Preview p={preview.data!} />}
          <MutationError error={create.error} />
          {preview.data && (
            <div className="mt-3 flex justify-end gap-2">
              <Button variant="secondary" onClick={() => onPick(null)}>Close preview</Button>
              <Button loading={create.isPending} disabled={readOnly} onClick={() => create.mutate(analysisId, { onSuccess: (r) => onSaved(r.id) })}>Save as import</Button>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function Preview({ p }: { p: Poc4Preview }) {
  const counts = p.items.reduce<Record<string, number>>((m, i) => ({ ...m, [i.entity_type]: (m[i.entity_type] ?? 0) + 1 }), {});
  return (
    <div className="space-y-2">
      <p className="text-sm font-medium">{p.process.title}</p>
      {p.process.summary && <p className="text-sm text-slate-600">{p.process.summary}</p>}
      <p className="text-sm text-slate-600">Would import: {Object.entries(counts).map(([k, n]) => `${n} ${label(k).toLowerCase()}`).join(", ") || "nothing"}. Nothing is saved until you choose “Save as import”.</p>
      {p.warnings.map((w) => <p key={w.code} role="status" className="rounded bg-amber-50 px-3 py-1.5 text-sm text-amber-800">{w.message}</p>)}
    </div>
  );
}

const itemTitle = (i: ImportItem) =>
  String(i.current_value.label ?? i.current_value.title ?? i.current_value.name ?? i.current_value.statement ?? i.source_entity_id ?? i.entity_type);

function ReviewImport({ caseId, importId, readOnly }: { caseId: string; importId: string; readOnly: boolean }) {
  const q = useImport(caseId, importId);
  const review = useReviewImportItem(caseId, importId);
  const apply = useApplyImport(caseId, importId);
  const [editing, setEditing] = useState<ImportItem | null>(null);
  const [result, setResult] = useState<ApplyResult | null>(null);
  if (q.isLoading) return <LoadingBlock text="Loading import…" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the import" />;
  const imp = q.data!;
  const open = imp.status === "imported" && !readOnly;
  return (
    <Card title="Review imported items" actions={open && (
      <Button loading={apply.isPending} disabled={imp.counts.accepted === 0} onClick={() => apply.mutate(undefined, { onSuccess: setResult })}>Apply accepted items ({imp.counts.accepted})</Button>
    )}>
      {imp.status !== "imported" && <p role="status" className="mb-3 rounded bg-slate-100 px-3 py-2 text-sm text-slate-700">This import is {label(imp.status).toLowerCase()} and can no longer be changed.</p>}
      {imp.validation_report.warnings?.map((w) => <p key={w.code} className="mb-2 rounded bg-amber-50 px-3 py-1.5 text-sm text-amber-800">{w.message}</p>)}
      <MutationError error={review.error} />
      <MutationError error={apply.error} />
      {result && (
        <div className="mb-3 space-y-1">
          <SuccessNote>Applied: {result.created.case_inputs} inputs, {result.created.benefit_items} benefit proposals, {result.created.assumptions} assumption proposals, {result.created.risks} risk proposals.</SuccessNote>
          {result.skipped.length > 0 && <p className="text-sm text-slate-600">Skipped {result.skipped.length}: {[...new Set(result.skipped.map((s) => s.message))].join("; ")}.</p>}
          <p className="text-sm text-slate-600">Proposals are not yet part of the analysis. Review them in the next stages: <Link className="underline" to={`/cases/${caseId}/review`}>Extract &amp; review</Link>.</p>
        </div>
      )}
      <Table caption="Imported items">
        <thead><tr><Th>Item</Th><Th>Becomes</Th><Th>POC 4 source</Th><Th>Checks</Th><Th>Decision</Th><Th /></tr></thead>
        <tbody className="divide-y divide-slate-100">
          {imp.items.map((i) => (
            <tr key={i.id} data-testid="import-item">
              <Td><p className="font-medium">{itemTitle(i)}</p>
                <p className="mt-0.5 flex flex-wrap gap-1">{i.is_ai_estimate && <Badge tone="amber">POC 4 AI estimate</Badge>}{i.user_edited && <Badge tone="blue">Edited</Badge>}</p></Td>
              <Td>{i.target_kind === "context_only" ? "Reference only" : label(i.target_kind)}</Td>
              <Td className="font-mono text-xs">{i.source_path}</Td>
              <Td>{i.validation_status === "ok" ? <span className="text-xs text-slate-500">OK</span> : (
                <div className={i.validation_status === "error" ? "text-red-700" : "text-amber-700"}><Badge tone={i.validation_status === "error" ? "red" : "amber"}>{label(i.validation_status)}</Badge>
                  <ul className="mt-1 list-disc pl-4 text-xs">{i.validation_messages.map((m, n) => <li key={n}>{m}</li>)}</ul></div>)}</Td>
              <Td><Badge tone={i.decision === "accepted" ? "green" : i.decision === "rejected" ? "red" : "slate"}>{label(i.decision)}</Badge></Td>
              <Td>{open && (
                <div className="flex gap-1">
                  <Button variant="secondary" aria-label={`Accept ${itemTitle(i)}`} disabled={review.isPending} onClick={() => review.mutate({ itemId: i.id, decision: "accepted" })}><CheckCircle2 className="h-4 w-4" /></Button>
                  <Button variant="secondary" aria-label={`Reject ${itemTitle(i)}`} disabled={review.isPending} onClick={() => review.mutate({ itemId: i.id, decision: "rejected" })}><XCircle className="h-4 w-4" /></Button>
                  {i.target_kind !== "context_only" && <Button variant="secondary" aria-label={`Edit ${itemTitle(i)}`} onClick={() => setEditing(i)}><Pencil className="h-4 w-4" /></Button>}
                </div>)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
      {editing && <EditItem item={editing} onClose={() => setEditing(null)} onSave={(v) => review.mutate({ itemId: editing.id, current_value: v }, { onSuccess: () => setEditing(null) })} saving={review.isPending} error={review.error} />}
    </Card>
  );
}

function EditItem({ item, onClose, onSave, saving, error }: { item: ImportItem; onClose: () => void; onSave: (v: Record<string, unknown>) => void; saving: boolean; error: unknown }) {
  const keys = Object.keys(item.mapped_value);
  const [f, setF] = useState<Record<string, string>>(() => Object.fromEntries(keys.map((k) => [k, item.current_value[k] === null || item.current_value[k] === undefined ? "" : String(item.current_value[k])])));
  const err = error instanceof ApiError ? error : null;
  const submit = () => {
    const changed: Record<string, unknown> = {};
    keys.forEach((k) => {
      const before = item.current_value[k] === null || item.current_value[k] === undefined ? "" : String(item.current_value[k]);
      if (f[k] !== before) changed[k] = f[k].trim() === "" ? null : f[k];
    });
    if (Object.keys(changed).length === 0) return onClose();
    onSave(changed);
  };
  return (
    <Modal title="Edit imported value" onClose={onClose}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <p className="text-xs text-slate-500">Your edit is stored next to the original POC 4 value, which is kept for traceability.</p>
        {keys.map((k) => <TextField key={k} label={label(k)} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} error={err?.fieldError(k)} />)}
        <MutationError error={error} />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" loading={saving}>Save</Button></div>
      </form>
    </Modal>
  );
}
