import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { saveSettings } from "../lib/settings";
import { requestFile } from "../lib/api";
import { renderAt as renderPageAt } from "./helpers";

const fetchMock = vi.fn();
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers });
const err = (status: number, code: string, message: string) => json({ detail: { code, message } }, status);

type Handler = (body: any) => Response | Promise<Response>;
/** Routes "METHOD /path" (no /api prefix, no query) to a handler; unmatched calls fail the test loudly. */
function route(table: Record<string, Handler>) {
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    const path = new URL(url, "http://x").pathname.replace(/^\/api/, "");
    const key = `${init?.method ?? "GET"} ${path}`;
    const h = table[key];
    if (!h) return Promise.resolve(err(500, "unrouted", `no route for ${key}`));
    return Promise.resolve(h(init?.body ? JSON.parse(String(init.body)) : undefined));
  });
}
const calls = (method: string, path: string) => fetchMock.mock.calls.filter(([u, i]) => (i?.method ?? "GET") === method && new URL(u, "http://x").pathname.endsWith(path));

const renderAt = renderPageAt;
const CASE = (over: Record<string, unknown> = {}) => ({
  id: "c1", title: "Invoice automation", mode: "integrated", status: "analysed", revision: 5, currency: "EUR", horizon_months: 36, discount_rate_annual: null,
  counts: { inputs: 0, costs: 0, benefits: 0, assumptions: 0 }, scenarios: [], created_at: "", updated_at: "", ...over,
});
const caseRoutes = (over: Record<string, unknown> = {}): Record<string, Handler> => ({
  "GET /business-cases": () => json({ items: [], next_cursor: null }),
  "GET /business-cases/c1": () => json(CASE(over)),
});

beforeEach(() => { vi.stubGlobal("fetch", fetchMock); fetchMock.mockReset(); saveSettings({ apiKey: "k" }); localStorage.setItem("poc6.selectedCase", "c1"); });
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

// ------------------------------------------------------------------ financial analysis (existing backend API, now connected)
const SCENARIO = (kind: string, name: string, net: string, roi: string | null) => ({
  id: `sr-${kind}`, kind, name, initial_investment: "120000.00", total_recurring_costs: "168500.00", total_costs: "288500.00", total_benefits: "490000.00",
  capacity_benefits: "0.00", net_benefit: net, roi, payback_months: kind === "expected" ? "14.33" : null, payback_status: kind === "expected" ? "reached" : "not_reached", npv: null,
  annual_summary: kind === "expected" ? [{ year: 1, months: 12, costs: "175700.00", benefits: "154000.00", net: "-21700.00", cumulative: "-21700.00" }] : [],
});
const ANALYSIS = (over: Record<string, unknown> = {}) => ({
  id: "a1", case_id: "c1", case_revision: 5, engine_version: "1.0.0", analysis_scope: "combined", stale: false, warnings: [{ code: "w", message: "Engine says careful" }],
  config: { currency: "EUR", horizon_months: 36, discount_rate_annual: null }, created_at: "2026-01-01T00:00:00Z",
  scenarios: [SCENARIO("worst", "Worst", "-69000.00", "-0.199307"), SCENARIO("expected", "Expected", "201500.00", "0.698440")],
  sensitivity: [{ driver_label: "Invoice triage time", parameter: "volume", net_benefit_low: "100000.00", net_benefit_high: "300000.00", rank: 1 }], ...over,
});

describe("Financial Analysis page", () => {
  it("shows an empty state when no analysis exists and runs it through the backend", async () => {
    let ran = false;
    route({ ...caseRoutes(), "GET /business-cases/c1/analysis": () => (ran ? json(ANALYSIS()) : err(404, "not_found", "Analysis not found")),
      "POST /business-cases/c1/analysis": () => { ran = true; return json(ANALYSIS(), 201); } });
    renderAt("/analysis");
    expect(await screen.findByText("No analysis yet")).toBeInTheDocument();
    expect(screen.queryByTestId("coming-soon")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Run analysis/ }));
    const table = await screen.findByRole("table", { name: "Scenario results" });
    expect(calls("POST", "/analysis")[0][1].body).toContain('"expected_revision":5');
    expect(within(table).getByText("Expected")).toBeInTheDocument();
    expect(within(table).getAllByText("Not calculated").length).toBeGreaterThan(0); // NPV is never invented
    expect(within(table).getByText("14.33 months")).toBeInTheDocument();
    expect(within(table).getByText("69.844%")).toBeInTheDocument();  // ROI string from the backend, moved to a percentage without arithmetic
    expect(screen.getByText("Engine says careful")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Sensitivity" })).toBeInTheDocument();
  });

  it("flags a stale analysis and surfaces backend validation errors", async () => {
    route({ ...caseRoutes(), "GET /business-cases/c1/analysis": () => json(ANALYSIS({ stale: true })),
      "POST /business-cases/c1/analysis": () => json({ detail: { code: "validation_failed", message: "2 validation errors", issues: [{ severity: "error", code: "x", path: "a", message: "first" }, { severity: "error", code: "y", path: "b", message: "second" }] } }, 422) });
    renderAt("/analysis");
    expect(await screen.findByText(/changed after this analysis was calculated/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Re-run analysis" }));
    expect(await screen.findByText("2 validation errors")).toBeInTheDocument();
    expect(screen.getByText("second")).toBeInTheDocument();
  });

  it("shows a real error state, not an empty one, when the analysis cannot be loaded", async () => {
    route({ ...caseRoutes(), "GET /business-cases/c1/analysis": () => err(500, "internal_error", "boom") });
    renderAt("/analysis");
    expect(await screen.findByText("Could not load the analysis")).toBeInTheDocument();
  });
});

// ------------------------------------------------------------------ POC 4 import
const ITEM = (over: Record<string, unknown>) => ({
  id: "i1", entity_type: "simulation_input", source_entity_id: "monthly_volume", source_path: "simulation.inputs.monthly_volume", target_kind: "case_input",
  original_value: { monthly_volume: 2000 }, mapped_value: { label: "Monthly volume", value_numeric: "2000", unit: "cases/month" },
  current_value: { label: "Monthly volume", value_numeric: "2000", unit: "cases/month" }, user_edited: false, decision: "pending", validation_status: "ok",
  validation_messages: [], is_ai_estimate: false, ...over,
});
const AI_ITEM = ITEM({ id: "i2", entity_type: "simulation_scenario", source_entity_id: "expected", source_path: "simulation.scenarios[1]", target_kind: "assumption",
  mapped_value: { statement: "POC 4 'expected' scenario assumes 35% time reduction" }, current_value: { statement: "POC 4 'expected' scenario assumes 35% time reduction" }, is_ai_estimate: true });
const BAD_ITEM = ITEM({ id: "i3", source_path: "simulation.scenarios[2]", validation_status: "error", validation_messages: ["time_reduction_pct must be between 0 and 100 (got 150)"],
  entity_type: "simulation_scenario", target_kind: "assumption", mapped_value: { statement: "bad" }, current_value: { statement: "bad" }, is_ai_estimate: true });
const IMPORT = (items: unknown[], over: Record<string, unknown> = {}) => ({
  id: "imp1", case_id: "c1", source_system: "poc4", source_ref: { analysis_id: "an1" }, source_version: "fp", source_stale: false, snapshot_hash: "h", status: "imported",
  validation_report: { summary: { ok: 1, warning: 0, error: 1 }, warnings: [] }, created_at: "2026-01-01T00:00:00Z", applied_at: null,
  items, counts: { items: items.length, accepted: 0, rejected: 0, pending: items.length, errors: 1 }, ...over,
});
const POC4 = { "GET /integrations": () => json({ items: [{ key: "poc4", configured: true, reachable: true }] }),
  "GET /integrations/poc4/documents": () => json({ items: [{ document_id: "d1", filename: "invoice-sop.pdf", status: "ready", created_at: null, analysis_id: "an1" }, { document_id: "d2", filename: "other.pdf", status: "ready", created_at: null, analysis_id: null }] }) };

describe("POC 4 import page", () => {
  it("explains when POC 4 is not configured and when it is unreachable", async () => {
    route({ ...caseRoutes(), "GET /business-cases/c1/imports": () => json({ items: [] }), "GET /integrations": () => json({ items: [{ key: "poc4", configured: false, reachable: false }] }) });
    const { unmount } = renderAt("/import");
    expect(await screen.findByText("POC 4 is not configured")).toBeInTheDocument();
    expect(screen.getByText("No imports yet")).toBeInTheDocument();
    unmount();
    route({ ...caseRoutes(), "GET /business-cases/c1/imports": () => json({ items: [] }), "GET /integrations": () => json({ items: [{ key: "poc4", configured: true, reachable: false }] }) });
    renderAt("/import");
    expect(await screen.findByText("POC 4 is not reachable")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check again" })).toBeInTheDocument();
  });

  it("shows an error when the document list cannot be loaded", async () => {
    route({ ...caseRoutes(), ...POC4, "GET /business-cases/c1/imports": () => json({ items: [] }), "GET /integrations/poc4/documents": () => err(503, "source_unavailable", "POC 4 is unavailable: request timed out") });
    renderAt("/import");
    expect(await screen.findByText("Could not load POC 4 documents")).toBeInTheDocument();
    expect(screen.getByText(/request timed out/)).toBeInTheDocument();
  });

  it("previews without saving, then saves a snapshot, reviews items and applies with the current revision", async () => {
    let saved = false;
    let item1 = ITEM({});
    route({
      ...caseRoutes(), ...POC4,
      "GET /business-cases/c1/imports": () => json({ items: saved ? [{ ...IMPORT([]), item_count: 2 }] : [] }),
      "GET /integrations/poc4/analyses/an1/preview": () => json({ source_system: "poc4", analysis_id: "an1", document_id: "d1", source_version: "fp", source_stale: false,
        process: { title: "Supplier invoice handling", summary: null }, items: [item1, AI_ITEM], warnings: [{ code: "ai_estimates", message: "POC 4 AI-generated estimate - not a confirmed saving; stays a proposal" }] }),
      "POST /business-cases/c1/imports": () => { saved = true; return json(IMPORT([item1, AI_ITEM]), 201); },
      "GET /business-cases/c1/imports/imp1": () => json(IMPORT([item1, AI_ITEM], { counts: { items: 2, accepted: item1.decision === "accepted" ? 1 : 0, rejected: 0, pending: 1, errors: 0 } })),
      "PATCH /business-cases/c1/imports/imp1/items/i1": (b) => { item1 = { ...item1, decision: b.decision ?? item1.decision }; return json(item1); },
      "POST /business-cases/c1/imports/imp1/apply": () => json({ import_id: "imp1", created: { case_inputs: 1, benefit_items: 0, assumptions: 0, risks: 0 }, skipped: [], revision: 6 }),
    });
    renderAt("/import");
    expect(await screen.findByText(/not confirmed savings/)).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Preview" }));
    expect(await screen.findByText("Supplier invoice handling")).toBeInTheDocument();
    expect(screen.getByText(/Nothing is saved until you choose/)).toBeInTheDocument();
    expect(calls("POST", "/imports")).toHaveLength(0);

    await userEvent.click(screen.getByRole("button", { name: "Save as import" }));
    const rows = await screen.findAllByTestId("import-item");
    expect(calls("POST", "/imports")[0][1].body).toContain('"analysis_id":"an1"');
    expect(within(rows[1]).getByText("POC 4 AI estimate")).toBeInTheDocument();
    expect(within(rows[0]).getByText("simulation.inputs.monthly_volume")).toBeInTheDocument();  // provenance: the POC 4 path is visible
    expect(screen.getByRole("button", { name: /Apply accepted items \(0\)/ })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Accept Monthly volume" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Apply accepted items \(1\)/ })).toBeEnabled());
    expect(calls("PATCH", "/items/i1")[0][1].body).toContain('"decision":"accepted"');
    await userEvent.click(screen.getByRole("button", { name: /Apply accepted items/ }));
    expect(await screen.findByText(/Applied: 1 inputs/)).toBeInTheDocument();
    expect(calls("POST", "/apply")[0][1].body).toContain('"expected_revision":5');
    expect(screen.getByRole("link", { name: "Extract & review" })).toHaveAttribute("href", "/cases/c1/review");
  });

  it("lets the user edit an imported value and shows validation errors from the backend", async () => {
    route({
      ...caseRoutes(), ...POC4,
      "GET /business-cases/c1/imports": () => json({ items: [{ ...IMPORT([]), item_count: 2 }] }),
      "GET /business-cases/c1/imports/imp1": () => json(IMPORT([ITEM({}), BAD_ITEM])),
      "PATCH /business-cases/c1/imports/imp1/items/i1": (b) => json(ITEM({ current_value: { ...ITEM({}).current_value, ...b.current_value }, user_edited: true })),
    });
    renderAt("/import");
    await userEvent.click(await screen.findByRole("button", { name: "Review" }));
    expect(await screen.findByText("time_reduction_pct must be between 0 and 100 (got 150)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit Monthly volume" }));
    const input = screen.getByLabelText("Value numeric");
    await userEvent.clear(input);
    await userEvent.type(input, "1800");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls("PATCH", "/items/i1")).toHaveLength(1));
    expect(JSON.parse(calls("PATCH", "/items/i1")[0][1].body)).toEqual({ current_value: { value_numeric: "1800" } }); // only the changed field is sent
  });

  it("shows backend refusal to apply (item errors) without pretending it worked", async () => {
    route({
      ...caseRoutes(), ...POC4,
      "GET /business-cases/c1/imports": () => json({ items: [{ ...IMPORT([]), item_count: 1 }] }),
      "GET /business-cases/c1/imports/imp1": () => json(IMPORT([ITEM({ decision: "accepted" })], { counts: { items: 1, accepted: 1, rejected: 0, pending: 0, errors: 0 } })),
      "POST /business-cases/c1/imports/imp1/apply": () => err(409, "import_has_errors", "1 accepted item(s) have errors: fix or reject them first"),
    });
    renderAt("/import");
    await userEvent.click(await screen.findByRole("button", { name: "Review" }));
    await userEvent.click(await screen.findByRole("button", { name: /Apply accepted items/ }));
    expect(await screen.findByText(/have errors: fix or reject them first/)).toBeInTheDocument();
    expect(screen.queryByText(/Applied:/)).not.toBeInTheDocument();
  });

  it("makes an applied import read-only", async () => {
    route({ ...caseRoutes(), ...POC4, "GET /business-cases/c1/imports": () => json({ items: [{ ...IMPORT([]), status: "applied", item_count: 1 }] }),
      "GET /business-cases/c1/imports/imp1": () => json(IMPORT([ITEM({ decision: "accepted" })], { status: "applied" })) });
    renderAt("/import");
    await userEvent.click(await screen.findByRole("button", { name: "View" }));
    expect(await screen.findByText(/can no longer be changed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Apply accepted items/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Accept Monthly volume/ })).not.toBeInTheDocument();
  });
});

// ------------------------------------------------------------------ reports
const REPORT = (over: Record<string, unknown> = {}) => ({
  id: "r1", case_id: "c1", version_no: 1, status: "draft", stage: null, error: null, case_revision: 5, analysis_id: "a1", formats_generated: ["md", "json"],
  started_at: null, finished_at: null, created_at: "2026-01-01T00:00:00Z", case_changed: false,
  content: { title: "Invoice automation", generated_at: "2026-01-01T00:00:00Z", report_version: 1, narrative: { verdict: "proceed_with_conditions" }, sections: [
    { key: "executive_summary", title: "Executive summary", paragraphs: ["Expected ROI is 69.8%."], bullets: [], from_narrative: true, tables: [
      { title: "Headline results (expected case)", columns: ["Measure", "Value"], rows: [["Net benefit over the horizon", { display: "EUR 201,500.00", raw: "201500.00", ref: { type: "scenario_result", id: "sr", field: "net_benefit" } }]] }] },
    { key: "risks", title: "Risks", paragraphs: [], bullets: ["Low adoption"], tables: [], from_narrative: false }] }, ...over,
});
const analysisOk = { "GET /business-cases/c1/analysis": () => json(ANALYSIS()) };

describe("Reports page", () => {
  it("shows the empty state and blocks generation until an analysis exists", async () => {
    route({ ...caseRoutes(), "GET /business-cases/c1/reports": () => json({ items: [] }), "GET /business-cases/c1/analysis": () => err(404, "not_found", "Analysis not found") });
    renderAt("/reports");
    expect(await screen.findByText("No reports yet")).toBeInTheDocument();
    expect(await screen.findByText("Run the financial analysis first.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Generate report/ })).toBeDisabled();
  });

  it("blocks generation when the analysis is stale", async () => {
    route({ ...caseRoutes(), "GET /business-cases/c1/reports": () => json({ items: [] }), "GET /business-cases/c1/analysis": () => json(ANALYSIS({ stale: true })) });
    renderAt("/reports");
    expect(await screen.findByText("The analysis is stale: re-run it first.")).toBeInTheDocument();
  });

  it("generates asynchronously, tracks status until the draft is ready, then previews it", async () => {
    let polls = 0, created = false;
    route({
      ...caseRoutes(), ...analysisOk,
      "GET /business-cases/c1/reports": () => json({ items: created ? [REPORT({ status: polls > 0 ? "draft" : "queued", content: undefined })] : [] }),
      "POST /business-cases/c1/reports": () => { created = true; return json({ id: "r1", status: "queued", status_url: "/api/reports/r1" }, 202); },
      "GET /reports/r1": () => { polls++; return json(polls === 1 ? REPORT({ status: "generating", stage: "narrative", content: undefined }) : REPORT()); },
    });
    renderAt("/reports");
    await userEvent.click(await screen.findByRole("button", { name: /Generate report/ }));
    expect(JSON.parse(calls("POST", "/reports")[0][1].body)).toEqual({ include_narrative: true, formats: ["md", "json"], expected_revision: 5 });
    expect(await screen.findByText(/Writing the narrative/)).toBeInTheDocument();  // status tracking
    const preview = await screen.findByRole("article", { name: "Report preview" }, { timeout: 8000 });  // polled again after 3 s
    expect(within(preview).getByText("Expected ROI is 69.8%.")).toBeInTheDocument();
    expect(within(preview).getByText("EUR 201,500.00")).toBeInTheDocument();
    expect(within(preview).getByText("Low adoption")).toBeInTheDocument();
  }, 15000);

  it("can generate without a narrative", async () => {
    route({ ...caseRoutes(), ...analysisOk, "GET /business-cases/c1/reports": () => json({ items: [] }),
      "POST /business-cases/c1/reports": () => json(REPORT(), 201) });
    renderAt("/reports");
    await userEvent.click(await screen.findByLabelText(/Write a narrative/));
    await userEvent.click(screen.getByRole("button", { name: /Generate report/ }));
    await waitFor(() => expect(calls("POST", "/reports")).toHaveLength(1));
    expect(JSON.parse(calls("POST", "/reports")[0][1].body).include_narrative).toBe(false);
  });

  it("shows a failed report with its error and retries it", async () => {
    let failed = true;
    route({
      ...caseRoutes(), ...analysisOk,
      "GET /business-cases/c1/reports": () => json({ items: [REPORT({ status: failed ? "failed" : "draft", content: undefined })] }),
      "GET /reports/r1": () => json(failed ? REPORT({ status: "failed", error: "provider_unavailable: no language model is available", content: undefined }) : REPORT()),
      "POST /reports/r1/retry": () => { failed = false; return json({ id: "r1", status: "queued" }, 202); },
    });
    renderAt("/reports");
    expect(await screen.findByText("Report generation failed")).toBeInTheDocument();
    expect(screen.getByText(/provider_unavailable/)).toBeInTheDocument();
    expect(screen.queryByRole("article")).not.toBeInTheDocument();  // a failed report never shows partial content
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("article", { name: "Report preview" })).toBeInTheDocument();
    expect(calls("POST", "/retry")).toHaveLength(1);
  });

  it("downloads through an authenticated request and never puts the key in the URL", async () => {
    const createUrl = vi.fn(() => "blob:fake"), revoke = vi.fn();
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: revoke }));
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    route({
      ...caseRoutes(), ...analysisOk,
      "GET /business-cases/c1/reports": () => json({ items: [REPORT({ content: undefined })] }),
      "GET /reports/r1": () => json(REPORT()),
      "GET /reports/r1/download": () => new Response("# Invoice automation", { status: 200, headers: { "Content-Disposition": 'attachment; filename="business-case-report-v1.md"' } }),
    });
    renderAt("/reports");
    await userEvent.click(await screen.findByRole("button", { name: "Download Markdown" }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    const [url, init] = calls("GET", "/download")[0];
    expect(String(url)).toContain("format=md");
    expect(String(url)).not.toMatch(/key/i);
    expect(init.headers["X-API-Key"]).toBe("k");
    expect(createUrl).toHaveBeenCalled();
    click.mockRestore();
  });

  it("shows a download error from the backend", async () => {
    route({ ...caseRoutes(), ...analysisOk, "GET /business-cases/c1/reports": () => json({ items: [REPORT({ content: undefined })] }), "GET /reports/r1": () => json(REPORT()),
      "GET /reports/r1/download": () => err(422, "format_not_generated", "format 'json' was not generated for this report") });
    renderAt("/reports");
    await userEvent.click(await screen.findByRole("button", { name: "Download JSON" }));
    expect(await screen.findByText(/was not generated for this report/)).toBeInTheDocument();
  });

  it("only allows finalising a draft when the case is approved", async () => {
    const base = { ...analysisOk, "GET /business-cases/c1/reports": () => json({ items: [REPORT({ content: undefined })] }), "GET /reports/r1": () => json(REPORT()) };
    route({ ...caseRoutes({ status: "analysed" }), ...base });
    const { unmount } = renderAt("/reports");
    expect(await screen.findByRole("button", { name: "Finalise" })).toBeDisabled();
    expect(screen.getByText(/can be finalised once the case is approved/)).toBeInTheDocument();
    unmount();

    let final = false;
    route({ ...caseRoutes({ status: "approved" }), ...base, "GET /reports/r1": () => json(REPORT({ status: final ? "final" : "draft" })),
      "POST /reports/r1/finalize": () => { final = true; return json(REPORT({ status: "final" })); } });
    renderAt("/reports");
    const btn = await screen.findByRole("button", { name: "Finalise" });
    expect(btn).toBeEnabled();
    await userEvent.click(btn);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Finalise" })).not.toBeInTheDocument());
    expect(calls("POST", "/finalize")).toHaveLength(1);
  });

  it("surfaces the backend refusal when finalising is rejected", async () => {
    route({ ...caseRoutes({ status: "approved" }), ...analysisOk, "GET /business-cases/c1/reports": () => json({ items: [REPORT({ content: undefined })] }), "GET /reports/r1": () => json(REPORT()),
      "POST /reports/r1/finalize": () => err(409, "stale_report", "The case changed after this report was generated; generate a new report") });
    renderAt("/reports");
    await userEvent.click(await screen.findByRole("button", { name: "Finalise" }));
    expect(await screen.findByText(/generate a new report/)).toBeInTheDocument();
  });

  it("marks a superseded report", async () => {
    route({ ...caseRoutes(), ...analysisOk, "GET /business-cases/c1/reports": () => json({ items: [REPORT({ status: "superseded", content: undefined })] }), "GET /reports/r1": () => json(REPORT({ status: "superseded" })) });
    renderAt("/reports");
    expect(await screen.findByText(/A newer report replaced this one/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Finalise" })).toBeNull();
  });
});

describe("requestFile", () => {
  it("sends the key in a header, parses the filename and maps errors", async () => {
    fetchMock.mockResolvedValueOnce(new Response("abc", { status: 200, headers: { "Content-Disposition": 'attachment; filename="x.md"' } }));
    const f = await requestFile("/reports/r1/download", { format: "md" });
    expect(f.filename).toBe("x.md");
    expect(String(fetchMock.mock.calls[0][0])).not.toContain("k=");
    expect(fetchMock.mock.calls[0][1].headers["X-API-Key"]).toBe("k");
    fetchMock.mockResolvedValueOnce(err(409, "report_not_ready", "still generating"));
    await expect(requestFile("/reports/r1/download")).rejects.toMatchObject({ status: 409, code: "report_not_ready" });
    fetchMock.mockRejectedValueOnce(new TypeError("fail"));
    await expect(requestFile("/reports/r1/download")).rejects.toMatchObject({ code: "client.network" });
    sessionStorage.clear();
    await expect(requestFile("/reports/r1/download")).rejects.toMatchObject({ code: "client.no_api_key" });
  });
});
