import { useEffect, useState } from "react";
import { FileText } from "lucide-react";
import { Badge, Button, Card, CheckboxField, EmptyState, ErrorState, LoadingBlock, MutationError } from "../../components/ui";
import { ReportView } from "../Reports";
import { SignOffBody } from "../SignOff";
import { dateTime } from "../../lib/format";
import { useAnalysis, useCreateReport, useReports, useReviewStatus } from "../../lib/queries";
import type { CaseDetail } from "../../lib/types";

/** Stage 5. Generates the report (a DRAFT until approved), offers the Word, PowerPoint and Excel downloads, and the approval form (typed name, not verified). */
export function StageReport({ c, readOnly }: { c: CaseDetail; readOnly: boolean }) {
  const list = useReports(c.id);
  const analysis = useAnalysis(c.id);
  const review = useReviewStatus(c.id);
  const create = useCreateReport(c.id);
  const [selected, setSelected] = useState<string | null>(null);
  const [showStatus, setShowStatus] = useState(false);
  const [narrative, setNarrative] = useState(true);
  const reports = list.data?.items ?? [];
  const approved = !!review.data?.approval;
  useEffect(() => { if (!selected && reports.length) setSelected(reports[0].id); }, [reports.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const active = reports.some((r) => r.status === "queued" || r.status === "generating");
  const blocked = !analysis.data ? "Calculate the financial results first (step 4)."
    : analysis.data.stale ? "The case changed. Recalculate the financial results (step 4) first."
    : analysis.data.analysis_scope !== "combined" ? "The results need both costs and benefits."
    : review.data && !review.data.can_generate_report ? "Some AI proposals still need a decision (step 3)."
    : active ? "A report is being generated." : null;
  if (list.isLoading) return <LoadingBlock text="Loading reports…" />;
  if (list.isError) return <ErrorState error={list.error} onRetry={() => list.refetch()} title="Could not load reports" />;
  return (
    <div className="space-y-6">
      <Card title={<span className="inline-flex items-center gap-2">Business case report {approved ? <Badge tone="green">APPROVED</Badge> : <Badge tone="amber">DRAFT</Badge>}</span>}>
        <p className="text-sm text-slate-600">The report brings together the executive summary, problem, proposed solution, costs, benefits, financial results, risks and assumptions. It uses only accepted items and the system-calculated results.</p>
        <p className="mt-2 text-xs font-medium text-amber-700">{approved ? "The latest report is approved. The approver name was typed, not verified by login."
          : "Every new report is a draft for internal review until someone approves it below. The approver name is typed, not verified by login."}</p>
        {blocked && <p role="status" className="mt-3 text-sm text-amber-700">{blocked}</p>}
        <div className="mt-3"><CheckboxField label="Include an AI-written narrative" checked={narrative} onChange={(e) => setNarrative(e.target.checked)}
          hint="The AI drafts the summary and recommendation text, and every figure in it comes from the calculated results. Untick it to get only the stored data and results, for example if the narrative step keeps failing." /></div>
        <div className="mt-3"><MutationError error={create.error} onReload={() => create.reset()} /></div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <Button loading={create.isPending || active} disabled={!!blocked || readOnly || analysis.isLoading}
            onClick={() => create.mutate({ includeNarrative: narrative, formats: ["json", "md", "pptx", "xlsx", "docx"] }, { onSuccess: (r) => setSelected(r.id) })}><FileText className="h-4 w-4" />{reports.length ? "Generate a new draft report" : "Generate report"}</Button>
          {reports.length > 1 && (
            <label className="flex items-center gap-2 text-sm text-slate-600">Version
              <select value={selected ?? ""} onChange={(e) => setSelected(e.target.value)} className="rounded-lg border-0 py-1.5 pl-3 pr-8 text-sm ring-1 ring-inset ring-slate-300">
                {reports.map((r) => <option key={r.id} value={r.id}>v{r.version_no} · {dateTime(r.created_at)}</option>)}
              </select></label>
          )}
        </div>
      </Card>
      {selected ? <ReportView caseId={c.id} reportId={selected} caseStatus={c.status} simple />
        : !blocked && <EmptyState title="No report yet" description="Generate the first draft report. It takes a short while." />}
      <div>
        <Button variant="secondary" onClick={() => setShowStatus(!showStatus)}>{showStatus ? "Hide" : "Show"} review and sign-off status</Button>
        {showStatus && <div className="mt-4"><SignOffBody caseId={c.id} /></div>}
      </div>
    </div>
  );
}
