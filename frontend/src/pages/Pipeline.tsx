import { useState } from "react";
import { Link } from "react-router-dom";
import { Play, RefreshCw, XCircle } from "lucide-react";
import { CaseGate } from "../components/CaseGate";
import { WorkflowStepper } from "../components/WorkflowStepper";
import { Badge, Button, Card, CheckboxField, EmptyState, ErrorState, LoadingBlock, MutationError, PageHeader, SelectField, StatusBadge, SuccessNote, Table, Td, TextArea, Th } from "../components/ui";
import { dateTime, label } from "../lib/format";
import {
  useAgentRun, useAgentRuns, useApplyAgentRun, useCancelPipeline, usePipeline, usePipelines, useReloadCase, useResumePipeline, useReviewStatus,
  useRetryPipeline, useStartAgentRun, useStartPipeline,
} from "../lib/queries";
import { AGENTS, type AgentName, type AgentRun, type CaseDetail, type PipelineRun, type ScoperOutput } from "../lib/types";

const AGENT_LABEL: Record<string, string> = { scoper: "Scoper", cost_modeller: "Cost Modeller", benefit_modeller: "Benefit Modeller", risk_sensitivity: "Risk & Sensitivity", output_builder: "Output Builder", analysis: "Financial analysis (engine)" };
export const agentLabel = (a: string) => AGENT_LABEL[a] ?? label(a);
const ACTIVE = ["queued", "running"];
const text = (v: unknown) => (typeof v === "string" ? v : v && typeof v === "object" && "message" in v ? String((v as { message: unknown }).message) : JSON.stringify(v));
const seconds = (a: string | null, b: string | null) => {
  if (!a || !b) return "—";
  const ms = new Date(b).getTime() - new Date(a).getTime();
  return Number.isNaN(ms) ? "—" : `${Math.max(0, Math.round(ms / 1000))} s`;
};

export function Pipeline() {
  return (
    <div>
      <PageHeader title="AI Analysis" subtitle="Run the AI agents. Everything they produce is a proposal that you review; nothing is accepted automatically." />
      <CaseGate>{(c, readOnly) => <><WorkflowStepper caseId={c.id} /><Body c={c} readOnly={readOnly} /></>}</CaseGate>
    </div>
  );
}

function Body({ c, readOnly }: { c: CaseDetail; readOnly: boolean }) {
  const pipelines = usePipelines(c.id);
  const [monitorId, setMonitorId] = useState<string | null>(null);
  const items = pipelines.data?.items ?? [];
  const activeId = monitorId ?? items[0]?.id ?? null;
  const running = items.some((p) => ACTIVE.includes(p.status));
  return (
    <div className="space-y-6">
      <StartCard c={c} readOnly={readOnly} running={running} onStarted={setMonitorId} />
      {activeId && <Monitor c={c} id={activeId} readOnly={readOnly} onOther={setMonitorId} />}
      <SingleRuns c={c} readOnly={readOnly} blocked={running} />
      <History caseId={c.id} pipelines={pipelines} onMonitor={setMonitorId} />
    </div>
  );
}

// ------------------------------------------------------------------ (a) start
function StartCard({ c, readOnly, running, onStarted }: { c: CaseDetail; readOnly: boolean; running: boolean; onStarted: (id: string) => void }) {
  const start = useStartPipeline(c.id);
  const reload = useReloadCase(c.id);
  const [picked, setPicked] = useState<Set<AgentName>>(new Set(AGENTS));
  const [from, setFrom] = useState("");
  const agents = AGENTS.filter((a) => picked.has(a));
  const problem = agents.length === 0 ? "Choose at least one agent." : from && !picked.has(from as AgentName) ? "The starting agent must be one of the chosen agents." : null;
  const toggle = (a: AgentName) => setPicked((s) => { const n = new Set(s); n.has(a) ? n.delete(a) : n.add(a); return n; });
  return (
    <Card title="Start the pipeline">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); start.mutate({ agents, ...(from ? { from_agent: from as AgentName } : {}) }, { onSuccess: (r) => onStarted(r.id) }); }}>
        <fieldset>
          <legend className="mb-2 text-sm font-medium text-slate-700">Agents to run</legend>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {AGENTS.map((a) => <CheckboxField key={a} label={agentLabel(a)} checked={picked.has(a)} onChange={() => toggle(a)} />)}
          </div>
        </fieldset>
        <div className="max-w-xs">
          <SelectField label="Start from (optional)" placeholder="First chosen agent" options={AGENTS.map((a) => ({ value: a, label: agentLabel(a) }))} value={from} onChange={(e) => setFrom(e.target.value)}
            hint="Earlier agents are skipped; their previous output is reused." />
        </div>
        <p className="text-xs text-slate-500">The pipeline pauses after the Scoper so you can confirm the scope. Proposals are sent to review, never accepted for you.</p>
        {problem && <p role="alert" className="text-sm text-red-600">{problem}</p>}
        {running && <p role="status" className="text-sm text-amber-700">A pipeline is already running for this case.</p>}
        <MutationError error={start.error} onReload={reload} />
        <Button type="submit" loading={start.isPending} disabled={readOnly || running || !!problem}><Play className="h-4 w-4" />Start pipeline</Button>
      </form>
    </Card>
  );
}

// ------------------------------------------------------------------ (b)(c)(d) monitor, checkpoints, cancel / retry
export function Monitor({ c, id, readOnly, onOther }: { c: CaseDetail; id: string; readOnly: boolean; onOther: (id: string) => void }) {
  const q = usePipeline(c.id, id);
  const cancel = useCancelPipeline(c.id, id);
  const retry = useRetryPipeline(c.id, id);
  const reload = useReloadCase(c.id);
  if (q.isLoading) return <LoadingBlock text="Loading pipeline run…" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the pipeline run" />;
  const p = q.data!;
  const live = ACTIVE.includes(p.status) || p.status === "awaiting_review";
  const step = Math.min(p.position + 1, Math.max(p.plan.length, 1));
  return (
    <Card title={<span className="inline-flex items-center gap-2">Pipeline run <StatusBadge status={p.status} /></span>}
      actions={!readOnly && (
        <>
          {live && <Button variant="secondary" loading={cancel.isPending} onClick={() => cancel.mutate()}><XCircle className="h-4 w-4" />Cancel pipeline</Button>}
          {(p.status === "failed" || p.status === "cancelled") && <Button loading={retry.isPending} onClick={() => retry.mutate(undefined, { onSuccess: (r) => onOther(r.id) })}><RefreshCw className="h-4 w-4" />Retry from the failed step</Button>}
        </>
      )}>
      <div className="space-y-4">
        <div aria-live="polite" className="text-sm text-slate-700">
          {ACTIVE.includes(p.status) ? <p className="flex items-center gap-2"><RefreshCw className="h-4 w-4 animate-spin" aria-hidden />Working… this page updates automatically.</p>
            : <p>{p.status === "succeeded" ? "Finished." : p.status === "awaiting_review" ? "Paused for your review." : `Stopped (${label(p.status).toLowerCase()}).`}</p>}
          {p.plan.length > 0 && <p className="mt-1">Step {step} of {p.plan.length}</p>}
        </div>
        <MutationError error={cancel.error} onReload={reload} />
        <MutationError error={retry.error} onReload={reload} />
        {p.error && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800"><p className="font-medium">Pipeline error</p><p>{p.error}</p></div>}
        {p.blocked_agents.length > 0 && <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800"><p className="font-medium">Blocked agents</p>
          <ul className="list-disc pl-5">{p.blocked_agents.map((b, i) => <li key={i}>{text(b)}</li>)}</ul></div>}
        {p.warnings.length > 0 && <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800"><p className="font-medium">Warnings</p>
          <ul className="list-disc pl-5">{p.warnings.map((w, i) => <li key={i}>{text(w)}</li>)}</ul></div>}
        <Progress p={p} />
        {p.status === "awaiting_review" && <Checkpoint c={c} p={p} readOnly={readOnly} />}
      </div>
    </Card>
  );
}

function Progress({ p }: { p: PipelineRun }) {
  return (
    <Table caption="Pipeline progress">
      <thead><tr><Th>Step</Th><Th>Status</Th><Th>Started</Th><Th>Finished</Th><Th>Error</Th></tr></thead>
      <tbody className="divide-y divide-slate-100">
        {p.plan.map((s, i) => {
          const run = p.agents.filter((a) => a.agent === s).at(-1);
          const state = run?.status ?? (p.status === "succeeded" || i < p.position ? "succeeded" : i === p.position && ACTIVE.includes(p.status) ? "running" : "pending");
          return (
            <tr key={`${s}-${i}`}>
              <Td className="font-medium">{i + 1}. {agentLabel(s)}</Td><Td><StatusBadge status={state} /></Td>
              <Td>{run?.started_at ? dateTime(run.started_at) : "—"}</Td><Td>{run?.finished_at ? dateTime(run.finished_at) : "—"}</Td><Td className="max-w-xs text-red-700">{run?.error ?? ""}</Td>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}

function Checkpoint({ c, p, readOnly }: { c: CaseDetail; p: PipelineRun; readOnly: boolean }) {
  const resume = useResumePipeline(c.id, p.id);
  const reload = useReloadCase(c.id);
  const review = useReviewStatus(c.id);
  const pend = review.data?.pending;
  const proposed = !pend ? null : p.awaiting === "item_review" ? pend.cost_items + pend.benefit_items + pend.assumptions : pend.risks + pend.scenarios;
  const heading = p.awaiting === "scope_review" ? "Confirm the scope" : p.awaiting === "item_review" ? "Review the cost, benefit and assumption proposals" : p.awaiting === "risk_review" ? "Review the risks and scenarios" : "Review needed";
  return (
    <section aria-label="Review checkpoint" className="rounded-lg border border-amber-300 bg-amber-50/60 p-4">
      <h3 className="text-sm font-semibold text-slate-900">{heading}</h3>
      {p.message && <p className="mt-1 text-sm text-slate-700">{p.message}</p>}
      <div className="mt-3 space-y-3">
        {p.awaiting === "scope_review" ? (
          <ScoperScope c={c} runId={p.agents.filter((a) => a.agent === "scoper").at(-1)?.agent_run_id} submitLabel="Confirm scope and continue" loading={resume.isPending} disabled={readOnly}
            onSubmit={(scope) => resume.mutate(scope)} />
        ) : (
          <>
            <p className="text-sm text-slate-700">
              {p.awaiting === "item_review" ? "Review the proposals, then continue." : "Review the risks and scenarios, then continue."}{" "}
              <Link className="font-medium text-brand-700 underline" to={`/cases/${c.id}/analysis`}>{p.awaiting === "item_review" ? "Go to the proposals below" : "Go to the risks and scenarios below"}</Link>
            </p>
            {proposed !== null && proposed > 0 && <p role="status" className="text-sm font-medium text-amber-800">{proposed} still proposed. Only accepted rows count in the model; continuing leaves them unreviewed.</p>}
            {proposed === 0 && <p role="status" className="text-sm text-emerald-700">Nothing is waiting for a decision.</p>}
            <Button loading={resume.isPending} disabled={readOnly} onClick={() => resume.mutate({})}>Continue</Button>
          </>
        )}
        <MutationError error={resume.error} onReload={reload} />
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ scope editor (pipeline checkpoint and single Scoper run)
type Scope = { scope_summary?: string; out_of_scope?: string; overwrite_scope?: boolean };
function ScoperScope({ c, runId, submitLabel, loading, disabled, onSubmit }: { c: CaseDetail; runId?: string; submitLabel: string; loading: boolean; disabled?: boolean; onSubmit: (s: Scope) => void }) {
  const q = useAgentRun(runId);
  if (!runId) return <p className="text-sm text-slate-600">The Scoper output is not available.</p>;
  if (q.isLoading) return <LoadingBlock text="Loading the Scoper output…" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the Scoper output" />;
  return <ScopeForm c={c} out={(q.data!.output ?? {}) as ScoperOutput} submitLabel={submitLabel} loading={loading} disabled={disabled} onSubmit={onSubmit} />;
}
function ScopeForm({ c, out, submitLabel, loading, disabled, onSubmit }: { c: CaseDetail; out: ScoperOutput; submitLabel: string; loading: boolean; disabled?: boolean; onSubmit: (s: Scope) => void }) {
  const [summary, setSummary] = useState(out.scope_summary ?? "");
  const [outOfScope, setOutOfScope] = useState((out.out_of_scope ?? []).join("\n"));
  const [overwrite, setOverwrite] = useState(false);
  const list = (title: string, rows?: string[]) => rows && rows.length > 0 ? <div><p className="text-xs font-semibold text-slate-600">{title}</p><ul className="list-disc pl-5 text-sm text-slate-700">{rows.map((r, i) => <li key={i}>{r}</li>)}</ul></div> : null;
  return (
    <div className="space-y-3">
      <TextArea label="Scope summary" rows={4} value={summary} onChange={(e) => setSummary(e.target.value)} />
      <TextArea label="Out of scope" rows={3} value={outOfScope} onChange={(e) => setOutOfScope(e.target.value)} hint="One item per line." />
      {c.scope_summary && <CheckboxField label="Replace the scope already saved on the case" hint="Without this the saved scope is kept and the server may refuse." checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} />}
      {out.required_inputs && out.required_inputs.length > 0 && (
        <div><p className="text-xs font-semibold text-slate-600">Required inputs</p>
          <ul className="list-disc pl-5 text-sm text-slate-700">{out.required_inputs.map((r) => <li key={r.key}>{r.label} <Badge tone={r.status === "provided" ? "green" : "amber"}>{label(r.status)}</Badge> <span className="text-slate-500">{r.why_needed}</span></li>)}</ul></div>
      )}
      {list("Assumptions proposed", out.assumptions?.map((a) => a.statement))}
      {list("Missing information", out.missing_information)}
      {list("Clarifying questions", out.clarifying_questions)}
      <Button loading={loading} disabled={disabled} onClick={() => onSubmit({
        ...(summary.trim() ? { scope_summary: summary.trim() } : {}), ...(outOfScope.trim() ? { out_of_scope: outOfScope.trim() } : {}), ...(overwrite ? { overwrite_scope: true } : {}),
      })}>{submitLabel}</Button>
    </div>
  );
}

// ------------------------------------------------------------------ (f) single agent runs
function SingleRuns({ c, readOnly, blocked }: { c: CaseDetail; readOnly: boolean; blocked: boolean }) {
  const start = useStartAgentRun(c.id);
  const reload = useReloadCase(c.id);
  const [run, setRun] = useState<{ id: string; agent: AgentName } | null>(null);
  return (
    <Card title="Run a single agent">
      <p className="mb-3 text-sm text-slate-600">Run one agent on its own. When it finishes, send its proposals to review.</p>
      {blocked && <p role="status" className="mb-3 text-sm text-amber-700">A pipeline is running for this case; wait for it to finish.</p>}
      <div className="flex flex-wrap gap-2">
        {AGENTS.map((a) => <Button key={a} variant="secondary" disabled={readOnly || blocked || start.isPending} onClick={() => start.mutate(a, { onSuccess: (r) => setRun({ id: r.id, agent: a }) })}>Run {agentLabel(a)}</Button>)}
      </div>
      <div className="mt-3"><MutationError error={start.error} onReload={reload} /></div>
      {run && <RunTracker key={run.id} c={c} id={run.id} agent={run.agent} readOnly={readOnly} />}
    </Card>
  );
}

function RunTracker({ c, id, agent, readOnly }: { c: CaseDetail; id: string; agent: AgentName; readOnly: boolean }) {
  const q = useAgentRun(id);
  const apply = useApplyAgentRun(c.id);
  const reload = useReloadCase(c.id);
  if (q.isLoading) return <LoadingBlock text="Starting the agent…" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the agent run" />;
  const r = q.data!;
  const created = apply.data ? Object.entries(apply.data.created).map(([k, v]) => `${v} ${label(k).toLowerCase()}`).join(", ") : "";
  return (
    <div className="mt-4 space-y-3 rounded-lg border border-slate-200 p-4" aria-live="polite">
      <p className="flex items-center gap-2 text-sm font-medium">{agentLabel(agent)} <StatusBadge status={r.status} /></p>
      {ACTIVE.includes(r.status) && <p className="text-sm text-slate-600">Working… this page updates automatically.</p>}
      {r.status === "failed" && <p role="alert" className="text-sm text-red-700">{r.error ?? "The agent run failed."}</p>}
      {r.status === "succeeded" && agent === "output_builder" && <p className="text-sm text-slate-600">The Output Builder drafts the report narrative; it has no proposals to review. It is used when you generate a report.</p>}
      {r.status === "succeeded" && agent === "scoper" && !apply.isSuccess && (
        <ScopeForm c={c} out={(r.output ?? {}) as ScoperOutput} submitLabel="Confirm scope and send assumptions to review" loading={apply.isPending} disabled={readOnly} onSubmit={(scope) => apply.mutate({ id, scope })} />
      )}
      {r.status === "succeeded" && agent !== "output_builder" && agent !== "scoper" && !apply.isSuccess && (
        <Button loading={apply.isPending} disabled={readOnly} onClick={() => apply.mutate({ id })}>Send proposals to review</Button>
      )}
      <MutationError error={apply.error} onReload={reload} />
      {apply.isSuccess && (
        <SuccessNote>{apply.data.already_applied ? "These proposals were already sent to review." : `Sent to review${created ? `: ${created}` : ""}.`}{" "}
          <Link className="font-medium underline" to={`/cases/${c.id}/analysis`}>Review the proposals</Link></SuccessNote>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ (e) history
function History({ caseId, pipelines, onMonitor }: { caseId: string; pipelines: ReturnType<typeof usePipelines>; onMonitor: (id: string) => void }) {
  const runs = useAgentRuns(caseId);
  const [open, setOpen] = useState<string | null>(null);
  const list = runs.data?.items ?? [];
  return (
    <div className="space-y-6">
      <Card title="Pipeline runs">
        {pipelines.isLoading ? <LoadingBlock text="Loading pipeline runs…" /> : pipelines.isError ? <ErrorState error={pipelines.error} onRetry={() => pipelines.refetch()} title="Could not load pipeline runs" />
          : (pipelines.data?.items.length ?? 0) === 0 ? <EmptyState title="No pipeline runs yet" description="Start the pipeline above to analyse this case." />
          : (
            <Table caption="Pipeline runs">
              <thead><tr><Th>Started</Th><Th>Status</Th><Th>Agents</Th><Th>Error</Th><Th /></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {pipelines.data!.items.map((p) => (
                  <tr key={p.id}>
                    <Td>{dateTime(p.started_at ?? p.created_at)}</Td><Td><StatusBadge status={p.status} /></Td>
                    <Td>{p.plan.filter((s) => s !== "analysis").map(agentLabel).join(", ")}</Td><Td className="max-w-xs text-red-700">{p.error ?? ""}</Td>
                    <Td><Button variant="ghost" onClick={() => onMonitor(p.id)}>Monitor</Button></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      </Card>
      <Card title="Agent execution history">
        {runs.isLoading ? <LoadingBlock text="Loading agent runs…" /> : runs.isError ? <ErrorState error={runs.error} onRetry={() => runs.refetch()} title="Could not load agent runs" />
          : list.length === 0 ? <EmptyState title="No agent runs yet" description="Runs appear here with their model, tokens and result." />
          : (
            <Table caption="Agent runs">
              <thead><tr><Th>Agent</Th><Th>Status</Th><Th>Provider / model</Th><Th>Prompt</Th><Th>Tokens in / out</Th><Th>Attempts</Th><Th>Started</Th><Th>Finished</Th><Th>Duration</Th><Th>Proposals sent</Th><Th>Error</Th><Th /></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {list.map((r) => (
                  <RunRows key={r.id} r={r} open={open === r.id} onToggle={() => setOpen(open === r.id ? null : r.id)} />
                ))}
              </tbody>
            </Table>
          )}
      </Card>
    </div>
  );
}

function RunRows({ r, open, onToggle }: { r: AgentRun; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr data-testid="agent-run-row">
        <Td className="font-medium">{agentLabel(r.agent)}</Td><Td><StatusBadge status={r.status} /></Td>
        <Td>{[r.provider, r.model].filter(Boolean).join(" / ") || "—"}</Td><Td>{r.prompt_version ?? "—"}</Td>
        <Td>{r.prompt_tokens ?? "—"} / {r.completion_tokens ?? "—"}</Td><Td>{r.attempt_count}</Td>
        <Td>{r.started_at ? dateTime(r.started_at) : "—"}</Td><Td>{r.finished_at ? dateTime(r.finished_at) : "—"}</Td><Td>{seconds(r.started_at, r.finished_at)}</Td>
        <Td>{r.proposals_applied === true ? "Yes" : r.proposals_applied === false || r.proposals_applied === null ? "No" : String(r.proposals_applied)}</Td>
        <Td className="max-w-xs text-red-700">{r.error ?? ""}</Td>
        <Td><Button variant="ghost" aria-expanded={open} aria-label={`${open ? "Hide" : "Show"} output of ${agentLabel(r.agent)} run`} onClick={onToggle}>{open ? "Hide output" : "Show output"}</Button></Td>
      </tr>
      {open && <tr><td colSpan={12} className="bg-slate-50 px-3 py-3"><RunOutput id={r.id} /></td></tr>}
    </>
  );
}

function RunOutput({ id }: { id: string }) {
  const q = useAgentRun(id);
  if (q.isLoading) return <LoadingBlock text="Loading output…" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the run output" />;
  return <pre aria-label="Agent output (read-only)" className="max-h-96 overflow-auto rounded bg-white p-3 text-xs text-slate-800">{JSON.stringify(q.data!.output ?? null, null, 2)}</pre>;
}
