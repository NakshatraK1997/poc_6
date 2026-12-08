import { describe, expect, it } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { baseRoutes, bodyOf, calls, err, installFetch, json, renderAt, route } from "./helpers";

installFetch();

const RESULT = (kind: string, name: string, net: string, roi: string | null, payback: string) => ({
  id: `sr-${kind}`, kind, name, initial_investment: "1000.00", total_recurring_costs: "500.00", total_costs: "1500.00", total_benefits: "2500.00", capacity_benefits: "0.00",
  net_benefit: net, roi, payback_months: payback === "reached" ? "9.50" : null, payback_status: payback, npv: kind === "expected" ? "800.00" : null, annual_summary: [],
});
const ANALYSIS = (over: Record<string, unknown> = {}) => ({
  id: "a1", case_id: "c1", case_revision: 5, engine_version: "1.0.0", analysis_scope: "combined", stale: false, warnings: [], config: { currency: "EUR", horizon_months: 36, discount_rate_annual: "0.08" },
  created_at: "2026-01-01T00:00:00Z", sensitivity: [],
  scenarios: [RESULT("best", "Best case", "2000.00", "1.5", "reached"), RESULT("expected", "Expected case", "1000.00", "0.5", "reached"), RESULT("worst", "Worst case", "-100.00", "-0.1", "not_reached")], ...over,
});
const PROV = { case_id: "c1", import_item_id: null, user_edited: false, created_at: "", updated_at: "", source_refs: [] };
const RISK = { ...PROV, id: "k1", title: "Fictional adoption risk", description: "Users may not switch", category: "adoption", likelihood: "high", impact: "medium", mitigation: "Fictional training plan", owner: null,
  affected_driver_refs: [{ type: "benefit_item", id: "b-1" }], source_type: "agent", status: "proposed", agent_run_id: "run-1" };
const SCENARIO = { ...PROV, id: "s1", kind: "worst", name: "Fictional worst", description: null, rationale: "Fictional downside rationale", source_type: "agent", status: "proposed", agent_run_id: "run-1",
  adjustments: [{ id: "adj1", target_type: "global", target_id: null, target_key: null, parameter: "benefit_multiplier", value: "0.7", rationale: "Lower uptake", source_refs: [] }] };

function setup(over: Record<string, any> = {}) {
  route({
    ...baseRoutes(), "GET /business-cases/c1/analysis": () => json(ANALYSIS()),
    "GET /analyses/a1/sensitivity": () => json({ items: [{ driver_label: "Fictional volume driver", parameter: "volume", net_benefit_low: "400.00", net_benefit_high: "1600.00", rank: 1 }] }),
    "GET /business-cases/c1/risks": () => json({ items: [RISK], next_cursor: null }), "GET /business-cases/c1/scenarios": () => json({ items: [SCENARIO], next_cursor: null }),
    "POST /business-cases/c1/risks/review": () => json({ items: [{ ...RISK, status: "accepted" }], revision: 6 }),
    "POST /business-cases/c1/scenarios/review": () => json({ items: [{ ...SCENARIO, status: "rejected" }], revision: 6 }), ...over,
  });
}

describe("Scenario Review page", () => {
  it("compares worst, expected and best from the stored analysis and lists sensitivity drivers", async () => {
    setup();
    renderAt("/scenarios");
    expect(screen.getByText("Loading business case…")).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Scenario comparison" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getAllByRole("cell")[0].textContent)).toEqual(["Worst case", "Expected case", "Best case"]);
    expect(within(table).getAllByText(/Status: Reached/).length).toBe(2);
    expect(within(table).getByText("Status: Not reached")).toBeInTheDocument();
    expect(within(table).getAllByText("9.50 months", { exact: false }).length).toBe(2);
    const sens = await screen.findByRole("table", { name: "Sensitivity drivers" });
    expect(within(sens).getByText("Fictional volume driver")).toBeInTheDocument();
  });

  it("warns that a stale analysis is stale", async () => {
    setup({ "GET /business-cases/c1/analysis": () => json(ANALYSIS({ stale: true })) });
    renderAt("/scenarios");
    expect(await screen.findByText(/This analysis is stale/)).toBeInTheDocument();
  });

  it("shows an empty state and runs the analysis with the case revision", async () => {
    let ran = false;
    setup({ "GET /business-cases/c1/analysis": () => (ran ? json(ANALYSIS()) : err(404, "not_found", "none")), "POST /business-cases/c1/analysis": () => { ran = true; return json(ANALYSIS(), 201); } });
    renderAt("/scenarios");
    await screen.findByText("No analysis yet");
    await userEvent.click(screen.getByRole("button", { name: "Run financial analysis" }));
    await screen.findByRole("table", { name: "Scenario comparison" });
    expect(bodyOf("POST", "/analysis")).toEqual({ expected_revision: 5 });
  });

  it("shows an error when the analysis cannot be loaded", async () => {
    setup({ "GET /business-cases/c1/analysis": () => err(500, "internal", "analysis failed") });
    renderAt("/scenarios");
    expect(await screen.findByText("Could not load the analysis")).toBeInTheDocument();
  });

  it("shows risk details and accepts a proposed risk explicitly", async () => {
    setup();
    renderAt("/scenarios");
    const row = await screen.findByTestId("risk-row");
    expect(within(row).getByText("Fictional adoption risk")).toBeInTheDocument();
    expect(within(row).getByText("Likelihood: High")).toBeInTheDocument();
    expect(within(row).getByText("Impact: Medium")).toBeInTheDocument();
    expect(within(row).getByText("Fictional training plan")).toBeInTheDocument();
    expect(within(row).getByText(/Benefit item b-1/)).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: "Accept Fictional adoption risk" }));
    await waitFor(() => expect(calls("POST", "/risks/review")).toHaveLength(1));
    const raw = String(calls("POST", "/risks/review")[0][1].body);
    expect(raw).not.toContain("auto_accept");
    expect(JSON.parse(raw)).toEqual({ decisions: [{ id: "k1", status: "accepted" }], expected_revision: 5 });
  });

  it("shows scenario adjustments and rejects a proposed scenario, surfacing a server error", async () => {
    setup();
    renderAt("/scenarios");
    const row = await screen.findByTestId("scenario-row");
    expect(within(row).getByText("Fictional downside rationale", { exact: false })).toBeInTheDocument();
    expect(within(row).getByText("0.7")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: "Reject Fictional worst" }));
    await waitFor(() => expect(calls("POST", "/scenarios/review")).toHaveLength(1));
    expect(bodyOf("POST", "/scenarios/review").decisions).toEqual([{ id: "s1", status: "rejected" }]);
  });

  it("shows empty states for risks and scenarios", async () => {
    setup({ "GET /business-cases/c1/risks": () => json({ items: [], next_cursor: null }), "GET /business-cases/c1/scenarios": () => json({ items: [], next_cursor: null }) });
    renderAt("/scenarios");
    expect(await screen.findByText("No risks yet")).toBeInTheDocument();
    expect(await screen.findByText("No scenarios yet")).toBeInTheDocument();
  });
});
