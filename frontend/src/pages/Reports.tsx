import { useEffect, useState } from "react";
import { Download, FileText, RefreshCw } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { Badge, Button, Card, CheckboxField, EmptyState, ErrorState, LoadingBlock, MutationError, PageHeader, Table, TextArea, TextField, Td, Th } from "../components/ui";
import { dateTime, label } from "../lib/format";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { useAnalysis, useApproveReport, useCreateReport, useDownloadReport, useFinalizeReport, useReport, useReports, useRetryReport, useReviewStatus } from "../lib/queries";
import { REPORT_FORMATS, type CaseDetail, type ReportCell, type ReportFormat, type ReportOut, type ReportStatus } from "../lib/types";

const tone: Record<ReportStatus, "slate" | "amber" | "green" | "red" | "blue" | "indigo"> = {
  queued: "slate", generating: "blue", draft: "amber", final: "green", superseded: "slate", failed: "red",
};
const STAGE = { narrative: "Writing the narrative", validating: "Checking every figure against the stored results", rendering: "Rendering" } as Record<string, string>;
const FORMAT_LABEL: Record<string, string> = { md: "Markdown", json: "JSON", pptx: "PowerPoint (.pptx)", xlsx: "Excel (.xlsx)", docx: "Word (.docx)" };
const DRAFT_LABEL = "Draft for internal review - not approved for client delivery";
const cellText = (c: string | ReportCell) => (typeof c === "string" ? c : c.display);

/** Business case reports: generate (asynchronous), track status, preview, download, finalise. Figures come from the backend engine results. */
export function Reports() {
  return (
    <div>
      <PageHeader title="Reports" subtitle="Generate, review and download the business case report." />
      <CaseGate>{(c, readOnly) => <><WorkflowStepper caseId={c.id} /><ReportsBody c={c} readOnly={readOnly} /></>}</CaseGate>
    </div>
  );
}

function ReportsBody({ c, readOnly }: { c: CaseDetail; readOnly: boolean }) {
  const list = useReports(c.id);
  const analysis = useAnalysis(c.id);
  const create = useCreateReport(c.id);
  const [selected, setSelected] = useState<string | null>(null);
  const [narrative, setNarrative] = useState(true);
  const [formats, setFormats] = useState<Set<ReportFormat>>(new Set<ReportFormat>(["md", "json"]));
  const reports = list.data?.items ?? [];
  useEffect(() => { if (!selected && reports.length) setSelected(reports[0].id); }, [reports.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const active = reports.some((r) => r.status === "queued" || r.status === "generating");
  const noAnalysis = analysis.isSuccess && analysis.data === null;
  const stale = analysis.data?.stale === true;
  const incomplete = !!analysis.data && analysis.data.analysis_scope !== "combined";
  const blocked = noAnalysis ? "Run the financial analysis first." : stale ? "The analysis is stale: re-run it first." : incomplete ? "The analysis needs both costs and benefits." : active ? "A report is already being generated." : formats.size === 0 ? "Choose at least one format." : null;
  return (
    <div className="space-y-6">
      <Card title="Generate a report">
        <p className="text-sm text-slate-600">The report uses accepted costs, benefits, assumptions and risks and the stored results of the financial analysis. It never contains figures that are not in those results.</p>
        <div className="mt-3"><CheckboxField label="Write a narrative with the AI Output Builder" hint="Without it the report contains only the stored data and results." checked={narrative} onChange={(e) => setNarrative(e.target.checked)} /></div>
        <fieldset className="mt-3">
          <legend className="mb-1 text-sm font-medium text-slate-700">Formats</legend>
          <div className="flex flex-wrap gap-4">
            {REPORT_FORMATS.map((f) => <CheckboxField key={f} label={FORMAT_LABEL[f]} checked={formats.has(f)}
              onChange={(e) => setFormats((s) => { const n = new Set(s); e.target.checked ? n.add(f) : n.delete(f); return n; })} />)}
          </div>
        </fieldset>
        <p className="mt-2 text-xs font-medium text-amber-700">{DRAFT_LABEL}. Every export is a draft until a report is approved.</p>
        {blocked && <p role="status" className="mt-3 text-sm text-amber-700">{blocked}</p>}
        <MutationError error={create.error} onReload={() => create.reset()} />
        <div className="mt-3"><Button loading={create.isPending} disabled={!!blocked || analysis.isLoading} onClick={() => create.mutate({ includeNarrative: narrative, formats: REPORT_FORMATS.filter((f) => formats.has(f)) }, { onSuccess: (r) => setSelected(r.id) })}><FileText className="h-4 w-4" />Generate report</Button></div>
      </Card>
      <Card title="Reports for this case">
        {list.isLoading ? <LoadingBlock text="Loading reports…" /> : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} title="Could not load reports" />
          : reports.length === 0 ? <EmptyState title="No reports yet" description="Generate the first report once the analysis is up to date." />
          : (
            <Table caption="Reports">
              <thead><tr><Th>Version</Th><Th>Created</Th><Th>Status</Th><Th /></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {reports.map((r) => (
                  <tr key={r.id} data-testid="report-row">
                    <Td className="font-medium">v{r.version_no}</Td><Td>{dateTime(r.created_at)}</Td>
                    <Td><Badge tone={tone[r.status]}>{label(r.status)}</Badge></Td>
                    <Td><Button variant={selected === r.id ? "primary" : "secondary"} onClick={() => setSelected(r.id)}>Open</Button></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      </Card>
      {selected && <ReportView caseId={c.id} reportId={selected} caseStatus={c.status} readOnly={readOnly} />}
    </div>
  );
}

/** `simple` (the stage-5 view) offers only the Word, PowerPoint and Excel downloads and never a Finalise button: sign-off is not available in this version. */
export function ReportView({ caseId, reportId, caseStatus, simple }: { caseId: string; reportId: string; caseStatus: string; readOnly?: boolean; simple?: boolean }) {
  const q = useReport(reportId);
  const retry = useRetryReport(caseId, reportId);
  const finalize = useFinalizeReport(caseId, reportId);
  const download = useDownloadReport(reportId);
  const review = useReviewStatus(caseId);
  const hasPending = !!review.data && Object.values(review.data.pending).some((n) => n > 0); // the server refuses approval while proposals are undecided
  const approve = useApproveReport(caseId, reportId);
  const [approver, setApprover] = useState("");
  const [comment, setComment] = useState("");
  if (q.isLoading) return <LoadingBlock text="Loading report…" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the report" />;
  const r: ReportOut = q.data!;
  const ready = r.status === "draft" || r.status === "final" || r.status === "superseded";
  const canFinalize = r.status === "draft" && caseStatus === "approved" && !r.case_changed;
  return (
    <Card title={<span className="inline-flex items-center gap-2">Report v{r.version_no} <Badge tone={tone[r.status]}>{label(r.status)}</Badge></span>}
      actions={ready && (
        <div className="flex flex-wrap gap-2">
          {r.formats_generated.filter((f) => !simple || f === "pptx" || f === "xlsx" || f === "docx").map((f) => <Button key={f} variant="secondary" loading={download.isPending && download.variables === f} onClick={() => download.mutate(f as ReportFormat)}><Download className="h-4 w-4" />Download {FORMAT_LABEL[f] ?? f.toUpperCase()}</Button>)}
          {!simple && r.status === "draft" && <Button disabled={!canFinalize} loading={finalize.isPending} onClick={() => finalize.mutate()}>Finalise</Button>}
        </div>)}>
      {r.status === "final" && review.data?.approval && (
        <p role="status" className="mb-3 rounded bg-green-50 px-3 py-2 text-sm font-medium text-green-800">
          Approved by {review.data.approval.approver_name} on {dateTime(review.data.approval.decided_at)}. {review.data.approval.note}
          {review.data.approval.comment ? ` Comment: ${review.data.approval.comment}` : ""}</p>
      )}
      {r.status === "draft" && simple && !r.case_changed && (
        <form aria-label="Approve report" className="mb-4 space-y-3 rounded-lg border border-slate-200 p-4"
          onSubmit={(e) => { e.preventDefault(); approve.mutate({ approverName: approver.trim(), comment: comment.trim() }); }}>
          <p className="text-sm font-medium text-slate-900">Approve this report</p>
          <p className="text-xs text-slate-600">Type the name of the person approving. No login is needed, so the name is recorded as typed and is shown as not verified on the report and in every download. Approving removes the DRAFT label.</p>
          <TextField label="Approver name" required maxLength={120} value={approver} onChange={(e) => setApprover(e.target.value)} />
          <TextArea label="Comment (optional)" maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />
          <MutationError error={approve.error} onReload={() => approve.reset()} />
          <Button type="submit" loading={approve.isPending} disabled={!approver.trim() || hasPending}>Approve report</Button>
          {hasPending && <p className="text-xs text-amber-700">Decide the pending AI proposals (step 3) before approving.</p>}
        </form>
      )}
      {ready && r.status !== "final" && review.data?.can_deliver_to_client !== true && (
        <p role="note" className="mb-3 rounded bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800">{DRAFT_LABEL}.{review.data?.delivery_notice ? ` ${review.data.delivery_notice}` : ""}</p>
      )}
      <MutationError error={download.error} />
      <MutationError error={finalize.error} />
      {(r.status === "queued" || r.status === "generating") && (
        <div role="status" aria-live="polite" className="flex items-center gap-2 text-sm text-slate-600"><RefreshCw className="h-4 w-4 animate-spin" aria-hidden />
          {r.status === "queued" ? "Queued…" : `${STAGE[r.stage ?? ""] ?? "Generating"}…`} This page updates automatically.</div>
      )}
      {r.status === "failed" && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          <p className="font-medium">Report generation failed</p><p className="mt-1">{r.error}</p>
          <MutationError error={retry.error} />
          <div className="mt-3"><Button variant="secondary" loading={retry.isPending} onClick={() => retry.mutate()}>Retry</Button></div>
        </div>
      )}
      {r.status === "superseded" && <p role="status" className="mb-3 rounded bg-slate-100 px-3 py-2 text-sm text-slate-700">A newer report replaced this one. It is kept for reference.</p>}
      {!simple && r.status === "draft" && !canFinalize && <p className="mb-3 text-xs text-slate-500">{r.case_changed ? "The case changed after this report was generated; generate a new report." : "A report can be finalised once the case is approved."}</p>}
      {r.content && <Preview r={r} />}
    </Card>
  );
}

function Preview({ r }: { r: ReportOut }) {
  const c = r.content!;
  return (
    <article aria-label="Report preview" className="space-y-6">
      <header><h2 className="text-xl font-semibold text-slate-900">{c.title}</h2><p className="text-xs text-slate-500">Generated {dateTime(c.generated_at)}</p></header>
      {c.sections.map((s) => (
        <section key={s.key} aria-labelledby={`sec-${s.key}`}>
          <h3 id={`sec-${s.key}`} className="mb-1 text-base font-semibold text-slate-900">{s.title}</h3>
          {s.paragraphs.map((p, i) => <p key={i} className="mb-2 whitespace-pre-wrap text-sm text-slate-700">{p}</p>)}
          {s.bullets.length > 0 && <ul className="mb-2 list-disc space-y-0.5 pl-5 text-sm text-slate-700">{s.bullets.map((b, i) => <li key={i}>{b}</li>)}</ul>}
          {s.tables.map((t, ti) => (
            <div key={ti} className="mb-3">
              <p className="mb-1 text-xs font-medium text-slate-500">{t.title}</p>
              <Table caption={t.title}>
                <thead><tr>{t.columns.map((col) => <Th key={col}>{col}</Th>)}</tr></thead>
                <tbody className="divide-y divide-slate-100">{t.rows.map((row, ri) => <tr key={ri}>{row.map((cell, ci) => <Td key={ci}>{cellText(cell)}</Td>)}</tr>)}</tbody>
              </Table>
            </div>
          ))}
        </section>
      ))}
    </article>
  );
}
