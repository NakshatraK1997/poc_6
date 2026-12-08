import { Lock, ShieldAlert } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { Badge, Button, Card, ErrorState, LoadingBlock, PageHeader, Table, Td, Th } from "../components/ui";
import { label } from "../lib/format";
import { useAuthority, useReviewStatus } from "../lib/queries";
import type { ReviewStage } from "../lib/types";

// These two stages can never be completed in this version (no authentication), whatever a stale cache or response says.
const ALWAYS_BLOCKED = ["baseline_validation", "final_signoff"];
const tone = { done: "green", pending: "amber", blocked: "red" } as const;

/** Read-only review checklist. There is deliberately no call that records an approval: POST /approvals is always refused by the backend. */
export function SignOff() {
  return (
    <div>
      <PageHeader title="Review & sign-off" subtitle="What has been reviewed, what is pending, and why sign-off is not available yet." />
      <CaseGate>{(c) => <><WorkflowStepper caseId={c.id} /><SignOffBody caseId={c.id} /></>}</CaseGate>
    </div>
  );
}

export function SignOffBody({ caseId }: { caseId: string }) {
  const review = useReviewStatus(caseId);
  const auth = useAuthority();
  if (review.isLoading) return <LoadingBlock text="Loading review status…" />;
  if (review.isError) return <ErrorState error={review.error} onRetry={() => review.refetch()} title="Could not load the review status" />;
  const r = review.data!;
  const authority = auth.data ?? r.authority;
  const stages: ReviewStage[] = r.stages.map((s) => (ALWAYS_BLOCKED.includes(s.key) ? { ...s, state: "blocked" } : s));
  const pending = Object.entries(r.pending);
  return (
    <div className="space-y-6">
      <div role="alert" className="flex gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
        <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0" aria-hidden />
        <div className="space-y-2">
          <p className="font-semibold">Approval is not available</p>
          <p>{authority.reason}</p>
          <p>Authentication: <span className="font-mono">{authority.authentication}</span> · Individual identity verified: {authority.individual_identity_verified ? "yes" : "no"} · Approval enabled: {authority.approval_enabled ? "yes" : "no"}</p>
          {authority.required_to_enable.length > 0 && (
            <div><p className="font-medium">Needed before approval can be enabled</p><ul className="list-disc pl-5">{authority.required_to_enable.map((t) => <li key={t}>{t}</li>)}</ul></div>
          )}
        </div>
      </div>
      <Card title="Review stages">
        <Table caption="Review stages">
          <thead><tr><Th>Stage</Th><Th>Owner</Th><Th>State</Th><Th>Detail</Th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {stages.map((s) => (
              <tr key={s.key} data-testid="stage-row" data-state={s.state}>
                <Td className="font-medium">{s.label}</Td><Td>{s.owner_role}</Td>
                <Td><Badge tone={tone[s.state as keyof typeof tone] ?? "slate"}>{label(s.state)}</Badge></Td><Td className="max-w-md">{s.detail}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Card>
      <Card title="Waiting for a decision">
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {pending.map(([k, v]) => <li key={k} className="rounded-lg border border-slate-200 p-3"><p className="text-xs text-slate-500">{label(k)}</p><p className="text-2xl font-semibold">{v}</p></li>)}
        </ul>
      </Card>
      <Card title="Delivery">
        <p className="text-sm text-slate-700">{r.delivery_notice}</p>
        <p className="mt-2 text-sm text-slate-600">Report can be generated: {r.can_generate_report ? "yes" : "no"} · Ready for client delivery: {r.can_deliver_to_client ? "yes" : "no"}</p>
        <div className="mt-3">
          <Button disabled aria-describedby="approve-why"><Lock className="h-4 w-4" />Approve (unavailable)</Button>
          <p id="approve-why" className="mt-1 text-xs text-slate-500">Approval cannot be recorded because individual sign-in does not exist yet. Validate the figures with the client outside this tool.</p>
        </div>
      </Card>
    </div>
  );
}
