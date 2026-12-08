import { describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { baseRoutes, bodyOf, calls, err, fetchMock, installFetch, json, renderAt, REVIEW, route } from "./helpers";

installFetch();

const PIPELINE = (over: Record<string, unknown> = {}) => ({
  id: "p1", case_id: "c1", status: "running", awaiting: null, message: null, error: null, plan: ["scoper", "cost_modeller", "analysis"], position: 1,
  agents_requested: null, options: { pause_after_scoper: true }, analysis_id: null, blocked_agents: [], warnings: [], case_revision_at_start: 5,
  started_at: "2026-01-01T10:00:00Z", finished_at: null, created_at: "2026-01-01T10:00:00Z",
  agents: [{ agent: "scoper", status: "succeeded", agent_run_id: "r1", started_at: "2026-01-01T10:00:00Z", finished_at: "2026-01-01T10:00:05Z", error: null },
    { agent: "cost_modeller", status: "running", agent_run_id: "r2", started_at: "2026-01-01T10:00:06Z", finished_at: null, error: null }], ...over,
});
const RUN = (over: Record<string, unknown> = {}) => ({
  id: "r1", case_id: "c1", pipeline_run_id: "p1", agent: "scoper", status: "succeeded", attempt_count: 1, proposals_applied: false, provider: "fictional-provider", model: "fictional-model",
  prompt_tokens: 1200, completion_tokens: 340, case_revision: 5, prompt_version: "v1", error: null, started_at: "2026-01-01T10:00:00Z", finished_at: "2026-01-01T10:00:05Z",
  created_at: "2026-01-01T10:00:00Z", input_hash: "h", output: { scope_summary: "Fictional scope summary", out_of_scope: ["Payroll"], missing_information: ["Monthly volume"], clarifying_questions: ["Who owns the process?"],
    required_inputs: [{ key: "volume", label: "Invoice volume", why_needed: "drives cost", status: "missing" }], assumptions: [{ statement: "Fictional assumption" }] }, ...over,
});
const withPipeline = (p: Record<string, unknown>, extra = {}) => route({
  ...baseRoutes(), "GET /business-cases/c1/pipeline-runs": () => json({ items: [p], next_cursor: null }), [`GET /pipeline-runs/${p.id}`]: () => json(p), ...extra,
});

describe("AI Analysis page", () => {
  it("shows loading, then empty states for pipelines and agent runs", async () => {
    route(baseRoutes());
    renderAt("/pipeline");
    expect(screen.getByText("Loading business case…")).toBeInTheDocument();
    expect(await screen.findByText("No pipeline runs yet")).toBeInTheDocument();
    expect(await screen.findByText("No agent runs yet")).toBeInTheDocument();
  });

  it("shows an error state when the history cannot be loaded", async () => {
    route({ ...baseRoutes(), "GET /business-cases/c1/agent-runs": () => err(500, "internal", "history exploded") });
    renderAt("/pipeline");
    expect(await screen.findByText("Could not load agent runs")).toBeInTheDocument();
    expect(screen.getByText("history exploded")).toBeInTheDocument();
  });

  it("starts the pipeline without auto_accept and with the case revision", async () => {
    route({ ...baseRoutes(), "POST /business-cases/c1/pipeline-runs": () => json({ id: "p1", status: "queued" }, 202), "GET /pipeline-runs/p1": () => json(PIPELINE()) });
    renderAt("/pipeline");
    await userEvent.click(await screen.findByRole("button", { name: "Start pipeline" }));
    await screen.findByText(/Step 2 of 3/);
    const raw = String(calls("POST", "/pipeline-runs")[0][1].body);
    expect(raw).not.toContain("auto_accept");
    expect(JSON.parse(raw)).toEqual({ agents: ["scoper", "cost_modeller", "benefit_modeller", "risk_sensitivity", "output_builder"], options: { pause_after_scoper: true }, expected_revision: 5 });
    expect(screen.queryByRole("button", { name: /Retry/ })).not.toBeInTheDocument();
  });

  it("requires at least one agent", async () => {
    route(baseRoutes());
    renderAt("/pipeline");
    for (const name of ["Scoper", "Cost Modeller", "Benefit Modeller", "Risk & Sensitivity", "Output Builder"]) await userEvent.click(await screen.findByLabelText(name));
    expect(screen.getByText("Choose at least one agent.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start pipeline" })).toBeDisabled();
  });

  it("polls a running pipeline every few seconds and stops at a terminal status", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let polls = 0;
    withPipeline(PIPELINE(), { "GET /pipeline-runs/p1": () => { polls++; return json(polls < 2 ? PIPELINE() : PIPELINE({ status: "succeeded", position: 2, finished_at: "2026-01-01T10:01:00Z" })); } });
    renderAt("/pipeline");
    await screen.findByText(/Working…/);
    await vi.advanceTimersByTimeAsync(3200);
    await screen.findByText("Finished.");
    const done = polls;
    await vi.advanceTimersByTimeAsync(12000);
    expect(polls).toBe(done);
  });

  it("shows warnings, blocked agents and the error of a failed run, and offers retry only for failed or cancelled runs", async () => {
    withPipeline(PIPELINE({ status: "failed", error: "provider timeout", warnings: ["Fictional warning"], blocked_agents: [{ message: "risk_sensitivity needs a current analysis" }] }),
      { "POST /pipeline-runs/p1/retry": () => json({ id: "p2", status: "queued" }, 202), "GET /pipeline-runs/p2": () => json(PIPELINE({ id: "p2", status: "running" })) });
    renderAt("/pipeline");
    expect(await screen.findByText("Fictional warning")).toBeInTheDocument();
    expect(screen.getAllByText("provider timeout").length).toBeGreaterThan(0);
    expect(screen.getByText("risk_sensitivity needs a current analysis")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel pipeline" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Retry from the failed step/ }));
    await waitFor(() => expect(calls("POST", "/p1/retry")).toHaveLength(1));
    expect(bodyOf("POST", "/p1/retry")).toEqual({ expected_revision: 5 });
  });

  it("offers Cancel, not Retry, while running", async () => {
    withPipeline(PIPELINE(), { "POST /pipeline-runs/p1/cancel": () => json(PIPELINE({ status: "cancelled" })) });
    renderAt("/pipeline");
    await userEvent.click(await screen.findByRole("button", { name: "Cancel pipeline" }));
    await waitFor(() => expect(calls("POST", "/p1/cancel")).toHaveLength(1));
    expect(screen.queryByRole("button", { name: /Retry/ })).not.toBeInTheDocument();
  });

  it("lets the user edit and confirm the scope at the scope checkpoint", async () => {
    withPipeline(PIPELINE({ status: "awaiting_review", awaiting: "scope_review", message: "Confirm the scope before costing.", position: 0 }),
      { "GET /agent-runs/r1": () => json(RUN()), "POST /pipeline-runs/p1/resume": () => json({ id: "p1", status: "queued" }, 202) });
    renderAt("/pipeline");
    expect(await screen.findByText("Confirm the scope before costing.")).toBeInTheDocument();
    expect(await screen.findByText("Fictional assumption")).toBeInTheDocument();
    expect(screen.getByText("Monthly volume")).toBeInTheDocument();
    const summary = await screen.findByLabelText("Scope summary");
    expect(summary).toHaveValue("Fictional scope summary");
    await userEvent.clear(summary);
    await userEvent.type(summary, "Edited scope");
    await userEvent.click(screen.getByRole("button", { name: "Confirm scope and continue" }));
    await waitFor(() => expect(calls("POST", "/p1/resume")).toHaveLength(1));
    expect(bodyOf("POST", "/p1/resume")).toEqual({ scope_summary: "Edited scope", out_of_scope: "Payroll", expected_revision: 5 });
  });

  it("warns how many proposals are still unreviewed at the item checkpoint but still allows Continue", async () => {
    withPipeline(PIPELINE({ status: "awaiting_review", awaiting: "item_review", message: "Review the proposals." }),
      { "GET /business-cases/c1/review-status": () => json(REVIEW({ pending: { cost_items: 2, benefit_items: 1, assumptions: 0, risks: 0, scenarios: 0 } })), "POST /pipeline-runs/p1/resume": () => json({ id: "p1", status: "queued" }, 202) });
    renderAt("/pipeline");
    expect(await screen.findByText(/3 still proposed/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the proposals below" })).toHaveAttribute("href", "/cases/c1/analysis");
    const cont = screen.getByRole("button", { name: "Continue" });
    expect(cont).toBeEnabled();
    await userEvent.click(cont);
    await waitFor(() => expect(calls("POST", "/p1/resume")).toHaveLength(1));
    const raw = String(calls("POST", "/p1/resume")[0][1].body);
    expect(raw).not.toContain("auto_accept");
    expect(JSON.parse(raw)).toEqual({ expected_revision: 5 });
  });

  it("links the risk checkpoint to the risks and scenarios", async () => {
    withPipeline(PIPELINE({ status: "awaiting_review", awaiting: "risk_review", message: "Review risks." }));
    renderAt("/pipeline");
    expect(await screen.findByRole("link", { name: "Go to the risks and scenarios below" })).toHaveAttribute("href", "/cases/c1/analysis");
  });

  it("explains a missing LLM configuration", async () => {
    route({ ...baseRoutes(), "POST /business-cases/c1/pipeline-runs": () => err(503, "llm_not_configured", "No LLM provider is configured") });
    renderAt("/pipeline");
    await userEvent.click(await screen.findByRole("button", { name: "Start pipeline" }));
    expect(await screen.findByText(/LLM_PRIMARY_\*/)).toBeInTheDocument();
  });

  it("offers a reload when the pipeline is blocked by a conflict", async () => {
    route({ ...baseRoutes(), "POST /business-cases/c1/pipeline-runs": () => err(409, "case_locked", "The case is locked") });
    renderAt("/pipeline");
    await userEvent.click(await screen.findByRole("button", { name: "Start pipeline" }));
    expect(await screen.findByText("The case is locked")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
  });

  it("runs a single agent, then sends its proposals to review with an empty apply body", async () => {
    let status = "running";
    route({ ...baseRoutes(), "POST /business-cases/c1/agent-runs": () => json({ id: "r9", status: "queued" }, 202),
      "GET /agent-runs/r9": () => json(RUN({ id: "r9", agent: "cost_modeller", status, output: { cost_items: [] } })),
      "POST /agent-runs/r9/apply": () => { status = "succeeded"; return json({ created: { cost_items: 2 }, superseded: 0, already_applied: false, revision: 6 }); } });
    renderAt("/pipeline");
    await userEvent.click(await screen.findByRole("button", { name: "Run Cost Modeller" }));
    expect(bodyOf("POST", "/agent-runs")).toEqual({ agent: "cost_modeller", expected_revision: 5 });
    expect(screen.queryByRole("button", { name: "Send proposals to review" })).not.toBeInTheDocument();
    status = "succeeded";
    await userEvent.click(await screen.findByRole("button", { name: "Send proposals to review" }, { timeout: 6000 }));
    expect(await screen.findByText(/Sent to review: 2 cost items/)).toBeInTheDocument();
    expect(bodyOf("POST", "/r9/apply")).toEqual({});
    expect(String(calls("POST", "/r9/apply")[0][1].body)).not.toContain("auto_accept");
  }, 15000);

  it("sends confirm_scope when applying a single Scoper run", async () => {
    route({ ...baseRoutes(), "POST /business-cases/c1/agent-runs": () => json({ id: "r1", status: "queued" }, 202), "GET /agent-runs/r1": () => json(RUN()),
      "POST /agent-runs/r1/apply": () => json({ created: { assumptions: 1 }, superseded: 0, already_applied: false, revision: 6 }) });
    renderAt("/pipeline");
    await userEvent.click(await screen.findByRole("button", { name: "Run Scoper" }));
    await userEvent.click(await screen.findByRole("button", { name: "Confirm scope and send assumptions to review" }));
    await waitFor(() => expect(calls("POST", "/r1/apply")).toHaveLength(1));
    const body = bodyOf("POST", "/r1/apply");
    expect(body).toMatchObject({ confirm_scope: true, scope_summary: "Fictional scope summary" });
    expect(body).not.toHaveProperty("auto_accept");
  });

  it("lists the agent execution history and expands the read-only output", async () => {
    route({ ...baseRoutes(), "GET /business-cases/c1/agent-runs": () => json({ items: [RUN()], next_cursor: null }), "GET /agent-runs/r1": () => json(RUN()) });
    renderAt("/pipeline");
    const table = await screen.findByRole("table", { name: "Agent runs" });
    expect(within(table).getByText("fictional-provider / fictional-model")).toBeInTheDocument();
    expect(within(table).getByText("1200 / 340")).toBeInTheDocument();
    expect(within(table).getByText("5 s")).toBeInTheDocument();
    await userEvent.click(within(table).getByRole("button", { name: "Show output of Scoper run" }));
    expect(await screen.findByLabelText("Agent output (read-only)")).toHaveTextContent("Fictional scope summary");
    expect(fetchMock).toHaveBeenCalled();
  });
});
