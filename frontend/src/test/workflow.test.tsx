import { describe, expect, it } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { buildStages, narrativeState, reachableCount } from "../lib/stages";
import { baseRoutes, bodyOf, calls, CASE, err, installFetch, json, renderApp as renderAt, REVIEW, route, type Handler } from "./helpers";

installFetch();

const input = (key: string, over: Record<string, unknown> = {}) => ({
  id: `i-${key}`, case_id: "c1", category: "scope", key, label: key, value_numeric: null, value_text: "Fictional text", unit: null, notes: null, source_type: "agent",
  status: "proposed", import_item_id: null, agent_run_id: null, source_refs: [{ type: "document", path: "brief.txt" }], user_edited: false, created_at: "", updated_at: "", revision: 1, ...over,
});
const DOC = input("document_1", { value_text: "brief.txt", unit: "txt", status: "accepted", source_type: "user", notes: "extracted: TXT · 4,300 characters read · unverified", source_refs: [] });
const FIELDS = ["business_problem", "current_process", "proposed_solution", "expected_improvements", "available_metrics"].map((k) => input(`extract_${k}`, { value_text: `Fictional ${k}` }));
const flow = (over: Record<string, Handler> = {}, inputs: unknown[] = [DOC, ...FIELDS], caseOver: Record<string, unknown> = {}) => route({
  ...baseRoutes({ case: caseOver }),
  "GET /business-cases/c1/inputs": () => json({ items: inputs, next_cursor: null }),
  "GET /business-cases/c1/imports": () => json({ items: [] }),
  ...over,
});

const SCEN = (kind: string, name: string, n: string) => ({
  id: `s-${kind}`, kind, name, initial_investment: "100000.00", total_recurring_costs: "40000.00", total_costs: "140000.00", total_benefits: n, capacity_benefits: "0",
  net_benefit: `${n}-NET`, roi: "0.500000", payback_months: "14.00", payback_status: "reached", npv: null, annual_summary: [],
  run_rate: { basis: "last 12 months of the horizon", annual_operating_cost: "13333.00", monthly_operating_cost: "1111.00", annual_savings: "99999.00" },
});
const ANALYSIS = (over: Record<string, unknown> = {}) => ({
  id: "a1", case_id: "c1", case_revision: 5, engine_version: "e1", analysis_scope: "combined", stale: false, config: { currency: "EUR", horizon_months: 36, discount_rate_annual: null },
  scenarios: [SCEN("best", "Best case", "300000.00"), SCEN("worst", "Worst case", "100000.00"), SCEN("expected", "Expected case", "200000.00")], sensitivity: [], warnings: [], created_at: "2026-12-08T10:00:00Z", ...over,
});

describe("buildStages", () => {
  const status = (d: Parameters<typeof buildStages>[0]) => buildStages(d).map((s) => s.status);
  it("has the five stages in order", () => {
    expect(buildStages({}).map((s) => s.label)).toEqual(["Upload / Enter use case", "Extract & review", "AI analysis", "Financial analysis", "Business case report"]);
  });
  it("starts at stage 1 and only lets a user open up to the current stage", () => {
    const s = buildStages({ c: CASE() as never, inputs: [], review: REVIEW() as never });
    expect(s.map((x) => x.status)).toEqual(["current", "pending", "pending", "pending", "pending"]);
    expect(reachableCount(s)).toBe(1);
  });
  it("moves to review after a document is uploaded, and counts unconfirmed extracted fields", () => {
    const s = buildStages({ c: CASE() as never, inputs: [DOC, ...FIELDS] as never });
    expect(s.map((x) => x.status).slice(0, 2)).toEqual(["done", "current"]);
    expect(s[1].detail).toMatch(/5 extracted field\(s\) need your confirmation/);
  });
  it("treats information as confirmed only when required fields are accepted and none is pending", () => {
    const accepted = FIELDS.map((f) => ({ ...f, status: "accepted" })) as never;
    expect(narrativeState(accepted).confirmed).toBe(true);
    expect(narrativeState([...(accepted as never[]), { ...FIELDS[0], key: "extract_challenges", status: "proposed" }] as never).confirmed).toBe(false);
    expect(narrativeState(FIELDS.filter((f) => f.key !== "extract_proposed_solution").map((f) => ({ ...f, status: "accepted" })) as never).confirmed).toBe(false);
  });
  it("is done through the report once everything exists", () => {
    const accepted = FIELDS.map((f) => ({ ...f, status: "accepted" })) as never;
    const d = { c: CASE({ counts: { inputs: 5, costs: 2, benefits: 1, assumptions: 0 } }) as never, inputs: accepted, review: REVIEW() as never, analysis: ANALYSIS() as never,
      pipelines: [{ id: "p", status: "succeeded" }] as never, reports: [{ id: "r", status: "draft" }] as never };
    expect(status(d)).toEqual(["done", "done", "done", "done", "done"]);
    expect(status({ ...d, analysis: ANALYSIS({ stale: true }) as never, reports: [] })[3]).toBe("current");
  });
});

describe("navigation", () => {
  it("shows only the simplified sidebar entries", async () => {
    route({ ...baseRoutes(), "GET /business-cases": () => json({ items: [], next_cursor: null }) });
    renderAt("/");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("link").map((a) => a.textContent?.trim())).toEqual(["Dashboard", "Business Cases", "Create Business Case", "Reference", "Settings"]);
    for (const gone of ["Cost Modelling", "Benefit Modelling", "Assumptions", "POC 4 Import", "AI Analysis", "Proposal Review", "Financial Analysis", "Scenario Review", "Reports", "Review & sign-off", "Libraries"]) {
      expect(within(nav).queryByText(gone)).not.toBeInTheDocument();
    }
  });
  it("sends old bookmarks to the stage that now holds the feature", async () => {
    flow();
    renderAt("/pipeline");
    expect(await screen.findByRole("heading", { name: "3. AI analysis" })).toBeInTheDocument();
  });
  it("opens the current stage when a case is opened without a stage", async () => {
    flow({}, [], {});
    renderAt("/cases/c1");
    expect(await screen.findByRole("heading", { name: "1. Upload / Enter use case" })).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Business case stages" });
    expect(within(nav).getAllByRole("listitem")).toHaveLength(5);
  });
});

describe("Create Business Case", () => {
  it("creates the case with just a name and continues to stage 1", async () => {
    flow({ "POST /business-cases": () => json(CASE({ id: "c1", title: "Fictional new case", status: "draft" }), 201) }, []);
    renderAt("/create");
    await userEvent.type(await screen.findByLabelText(/Business case name/), "Fictional new case");
    await userEvent.click(screen.getByRole("button", { name: /Create and continue/ }));
    expect(await screen.findByRole("heading", { name: "1. Upload / Enter use case" })).toBeInTheDocument();
    expect(bodyOf("POST", "/business-cases")).toMatchObject({ title: "Fictional new case", mode: "independent" });
  });
});

describe("Stage 1: upload / enter", () => {
  it("makes document upload the primary option and uploads the file as multipart with the key in a header", async () => {
    const doc = { id: "d", filename: "brief.txt", file_type: "txt", status: "extracted", detail: "TXT · 20 characters read · unverified" };
    flow({ "POST /business-cases/c1/documents": () => json({ document: doc, extracted: ["business_problem", "proposed_solution"], missing: ["challenges", "current_process", "expected_improvements", "available_metrics"] }, 201) }, []);
    renderAt("/cases/c1/input");
    expect(await screen.findByRole("tab", { name: /Upload a document/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: /Enter a use case/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Import from POC 4/ })).toBeInTheDocument();
    const file = new File(["We triage invoices by hand."], "brief.txt", { type: "text/plain" });
    await userEvent.upload(screen.getByLabelText("Document file"), file);
    await userEvent.click(screen.getByRole("button", { name: /Upload and extract/ }));
    expect(await screen.findByText(/Extracted 2 of 6 details from brief.txt/)).toBeInTheDocument();
    const [url, init] = calls("POST", "/business-cases/c1/documents")[0];
    expect(String(url)).not.toMatch(/key|token/i); // the API key travels in a header, never in the URL
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).get("file")).toBeInstanceOf(File);
    expect(init.headers["X-API-Key"]).toBe("k");
    expect(init.headers["Content-Type"]).toBeUndefined();
  });
  it("lists uploaded documents with their extraction status", async () => {
    flow({}, [DOC, { ...DOC, id: "d2", key: "document_2", value_text: "broken.pdf", notes: "failed: PDF · text read, but automatic extraction is unavailable" }]);
    renderAt("/cases/c1/input");
    const rows = await screen.findAllByTestId("document-row");
    expect(within(rows[0]).getByText("brief.txt")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Extracted")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Extraction failed")).toBeInTheDocument();
    expect(screen.getByText(/Documents are evidence, not verified data/)).toBeInTheDocument();
  });
  it("rejects an unsupported file type in the browser without calling the API", async () => {
    flow({}, []);
    renderAt("/cases/c1/input");
    // fireEvent bypasses the input's accept filter, as a drag-and-drop or a renamed file would
    fireEvent.change(await screen.findByLabelText("Document file"), { target: { files: [new File(["x"], "virus.exe")] } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose a PDF, DOCX or TXT file.");
    expect(screen.getByRole("button", { name: /Upload and extract/ })).toBeDisabled();
    expect(calls("POST", "/documents")).toHaveLength(0);
  });
  it("shows the backend error when the upload is refused", async () => {
    flow({ "POST /business-cases/c1/documents": () => err(422, "document.unreadable", "The PDF file could not be read.") }, []);
    renderAt("/cases/c1/input");
    await userEvent.upload(await screen.findByLabelText("Document file"), new File(["%PDF"], "x.pdf"));
    await userEvent.click(screen.getByRole("button", { name: /Upload and extract/ }));
    expect(await screen.findByText(/The PDF file could not be read/)).toBeInTheDocument();
  });
  it("lets the user type the use case instead and saves it on the case", async () => {
    flow({ "PATCH /business-cases/c1": (b) => json(CASE(b)) }, []);
    renderAt("/cases/c1/input");
    await userEvent.click(await screen.findByRole("tab", { name: /Enter a use case/ }));
    await userEvent.type(screen.getByLabelText(/Use case name/), "Invoice triage");
    await userEvent.type(screen.getByLabelText(/What do you want to achieve/), "Classify supplier invoices automatically.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls("PATCH", "/business-cases/c1")).toHaveLength(1));
    expect(bodyOf("PATCH", "/business-cases/c1")).toMatchObject({ use_case_title: "Invoice triage", use_case_description: "Classify supplier invoices automatically." });
  });
  it("offers the POC 4 import inside the same stage", async () => {
    flow({ "GET /integrations": () => json({ items: [{ key: "poc4", configured: false, reachable: false }] }) }, []);
    renderAt("/cases/c1/input");
    await userEvent.click(await screen.findByRole("tab", { name: /Import from POC 4/ }));
    expect(await screen.findByText(/POC 4 values are AI-generated estimates, not confirmed savings/)).toBeInTheDocument();
    expect(await screen.findByText("POC 4 is not configured")).toBeInTheDocument();
  });
});

describe("Stage 2: extract and review", () => {
  it("shows extracted fields as editable, flags the missing one and requires the problem and solution", async () => {
    flow({}, [DOC, ...FIELDS.filter((f) => f.key !== "extract_proposed_solution")]);
    renderAt("/cases/c1/review");
    const problem = await screen.findByLabelText(/Business problem/);
    expect(problem).toHaveValue("Fictional business_problem");
    expect(screen.getAllByText(/Extracted from document · needs your check/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Missing: please provide this before you continue/)).toBeInTheDocument();
    expect(screen.getByText(/Not found\. Add it if you know it/)).toBeInTheDocument(); // the missing optional "Challenges"
    expect(screen.getByRole("button", { name: /Confirm information/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Continue to AI analysis/ })).toBeDisabled();
  });
  it("confirms: accepts edited and untouched fields, creates a typed one as the user's own, and never invents a value for a blank one", async () => {
    flow({
      "PATCH /business-cases/c1/inputs/i-extract_business_problem": (b) => json(input("extract_business_problem", { ...b, status: "accepted" })),
      "PATCH /business-cases/c1/inputs/i-extract_current_process": (b) => json(input("extract_current_process", { ...b })),
      "PATCH /business-cases/c1/inputs/i-extract_proposed_solution": (b) => json(input("extract_proposed_solution", { ...b })),
      "PATCH /business-cases/c1/inputs/i-extract_expected_improvements": (b) => json(input("extract_expected_improvements", { ...b })),
      "PATCH /business-cases/c1/inputs/i-extract_available_metrics": (b) => json(input("extract_available_metrics", { ...b })),
      "POST /business-cases/c1/inputs": (b) => json(input(b.key, { ...b, source_type: "user", status: "accepted" }), 201),
    });
    renderAt("/cases/c1/review");
    const problem = await screen.findByLabelText(/Business problem/);
    await userEvent.clear(problem);
    await userEvent.type(problem, "Edited problem");
    await userEvent.type(screen.getByLabelText(/Challenges/), "Typed by the user");
    await userEvent.click(screen.getByRole("button", { name: /Confirm information/ }));
    expect(await screen.findByText(/Confirmed\. These details will be used/)).toBeInTheDocument();
    expect(bodyOf("PATCH", "/inputs/i-extract_business_problem")).toMatchObject({ status: "accepted", value_text: "Edited problem" });
    expect(bodyOf("PATCH", "/inputs/i-extract_current_process")).toMatchObject({ status: "accepted" });
    expect(bodyOf("POST", "/business-cases/c1/inputs")).toMatchObject({ key: "extract_challenges", value_text: "Typed by the user", label: "Challenges" });
    expect(calls("POST", "/business-cases/c1/inputs")).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Continue to AI analysis/ })).toBeEnabled();
  });
  it("pre-fills the problem with a manually entered description for the user to confirm", async () => {
    flow({}, [], { use_case_description: "Fictional manual description." });
    renderAt("/cases/c1/review");
    expect(await screen.findByLabelText(/Business problem/)).toHaveValue("Fictional manual description.");
  });
  it("lets the user add the key figures (such as monthly volume) the agents need, without listing the document rows", async () => {
    flow({}, [DOC, ...FIELDS, input("monthly_volume", { category: "volume", value_numeric: "2000", value_text: null, unit: "cases/month", source_type: "user", status: "accepted", source_refs: [] })]);
    renderAt("/cases/c1/review");
    const card = (await screen.findByText("Key figures the AI needs")).closest("section")!;
    expect(within(card).getAllByText("monthly_volume").length).toBeGreaterThan(0);
    expect(within(card).queryByText("document_1")).not.toBeInTheDocument();
    expect(within(card).queryByText("extract_business_problem")).not.toBeInTheDocument();
    expect(within(card).getByRole("button", { name: /Add input/ })).toBeInTheDocument();
  });
  it("shows a backend error from confirming", async () => {
    flow({ "PATCH /business-cases/c1/inputs/i-extract_business_problem": () => err(422, "validation_failed", "Fictional validation problem") });
    renderAt("/cases/c1/review");
    await screen.findByLabelText(/Business problem/);
    await userEvent.type(screen.getByLabelText(/Business problem/), " more");
    await userEvent.click(screen.getByRole("button", { name: /Confirm information/ }));
    expect(await screen.findByText(/Fictional validation problem/)).toBeInTheDocument();
  });
});

const confirmed = [DOC, ...FIELDS.map((f) => ({ ...f, status: "accepted" }))];
describe("Stage 3: AI analysis", () => {
  it("has one run button that starts all five agents, and no technical agent configuration", async () => {
    flow({ "POST /business-cases/c1/pipeline-runs": () => json({ id: "p1", status: "queued" }, 202) }, confirmed);
    renderAt("/cases/c1/analysis");
    for (const a of ["Scoper", "Cost Modeller", "Benefit Modeller", "Risk & Sensitivity", "Output Builder"]) expect(await screen.findAllByText(a)).not.toHaveLength(0);
    expect(screen.queryByText(/Agents to run/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Start from/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Run a single agent/)).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Run AI analysis" }));
    await waitFor(() => expect(calls("POST", "/pipeline-runs")).toHaveLength(1));
    expect(bodyOf("POST", "/pipeline-runs")).toMatchObject({ agents: ["scoper", "cost_modeller", "benefit_modeller", "risk_sensitivity", "output_builder"], options: { pause_after_scoper: true } });
    expect(bodyOf("POST", "/pipeline-runs").options.auto_accept).toBeUndefined(); // proposals always need a human decision
  });
  it("cannot be run before the extracted information is confirmed", async () => {
    flow({}, [DOC, ...FIELDS]);
    renderAt("/cases/c1/analysis");
    expect(await screen.findByRole("button", { name: "Run AI analysis" })).toBeDisabled();
    expect(screen.getByText(/Confirm the extracted information first/)).toBeInTheDocument();
  });
  it("shows the AI proposals for review once the model has items", async () => {
    flow({
      "GET /business-cases/c1/cost-items": () => json({ items: [{ id: "k1", case_id: "c1", name: "Fictional build", cost_type: "one_time", cost_method: "fixed", category: "development", amount: "120000.00", status: "proposed", source_type: "agent", source_refs: [], user_edited: false, rationale: "r", confidence: "medium", evidence_type: "ai_inferred", start_month: 0 }], next_cursor: null }),
      "GET /business-cases/c1/benefit-items": () => json({ items: [], next_cursor: null }),
      "GET /business-cases/c1/assumptions": () => json({ items: [], next_cursor: null }),
      "GET /business-cases/c1/risks": () => json({ items: [], next_cursor: null }),
      "GET /business-cases/c1/scenarios": () => json({ items: [], next_cursor: null }),
    }, confirmed, { counts: { inputs: 5, costs: 1, benefits: 0, assumptions: 0 } });
    renderAt("/cases/c1/analysis");
    expect(await screen.findByText("Review the AI proposals")).toBeInTheDocument();
    expect(await screen.findByText("Fictional build")).toBeInTheDocument();
  });
});

describe("Stage 4: financial analysis", () => {
  const withAnalysis = (a: unknown) => flow({ "GET /business-cases/c1/analysis": () => json(a) }, confirmed, { counts: { inputs: 5, costs: 2, benefits: 1, assumptions: 0 } });
  it("shows the key figures exactly as the backend returned them and labels the three scenarios", async () => {
    withAnalysis(ANALYSIS());
    renderAt("/cases/c1/financials");
    const expected = await screen.findByRole("region", { name: "Expected case" });
    for (const k of ["Implementation cost", "Monthly operating cost", "Annual operating cost", "Expected annual savings", "Net benefit", "ROI"]) expect(within(expected).getByText(k)).toBeInTheDocument();
    expect(within(expected).getByText(/1,111\.00/)).toBeInTheDocument(); // monthly operating cost: a backend string, not a browser sum
    expect(within(expected).getByText(/99,999\.00/)).toBeInTheDocument(); // deliberately not 12 x anything
    expect(within(expected).getByText(/Payback: 14\.00 months/)).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Scenario comparison" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Result", "Conservative", "Expected", "Optimistic"]);
    expect(within(expected).getByText("DRAFT")).toBeInTheDocument();
  });
  it("runs the backend analysis from an empty state and never sends a figure", async () => {
    flow({ "GET /business-cases/c1/analysis": () => err(404, "not_found", "none"), "POST /business-cases/c1/analysis": () => json(ANALYSIS(), 201) }, confirmed, { counts: { inputs: 5, costs: 2, benefits: 1, assumptions: 0 } });
    renderAt("/cases/c1/financials");
    await userEvent.click(await screen.findByRole("button", { name: "Calculate financial results" }));
    await waitFor(() => expect(calls("POST", "/business-cases/c1/analysis")).toHaveLength(1));
    expect(Object.keys(bodyOf("POST", "/business-cases/c1/analysis"))).toEqual(["expected_revision"]);
  });
  it("warns about a stale analysis and blocks the next stage", async () => {
    withAnalysis(ANALYSIS({ stale: true }));
    renderAt("/cases/c1/financials");
    expect(await screen.findByText(/The case changed after these results were calculated/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Continue to the report/ })).toBeDisabled();
  });
});

describe("Stage 5: business case report", () => {
  const REPORT = (over: Record<string, unknown> = {}) => ({ id: "r1", case_id: "c1", version_no: 1, status: "draft", stage: null, error: null, case_revision: 5, analysis_id: "a1",
    formats_generated: ["json", "md", "pptx", "xlsx", "docx"], started_at: null, finished_at: null, created_at: "2026-12-08T10:00:00Z", case_changed: false,
    content: { title: "Fictional report", generated_at: "2026-12-08T10:00:00Z", report_version: 1, narrative: null, sections: [{ key: "executive_summary", title: "Executive summary", paragraphs: ["Fictional summary."], bullets: [], tables: [], from_narrative: false }] }, ...over });
  const ready = (reports: unknown[]) => flow({
    "GET /business-cases/c1/analysis": () => json(ANALYSIS()), "GET /business-cases/c1/reports": () => json({ items: reports }),
    "GET /business-cases/c1/review-status": () => json(REVIEW({ can_generate_report: true })), "GET /reports/r1": () => json(REPORT()),
    "POST /business-cases/c1/reports": () => json({ id: "r1", status: "queued" }, 202),
  }, confirmed, { counts: { inputs: 5, costs: 2, benefits: 1, assumptions: 0 } });
  it("generates a draft with Word, PowerPoint and Excel files", async () => {
    ready([]);
    renderAt("/cases/c1/report");
    expect((await screen.findAllByText("DRAFT")).length).toBeGreaterThan(0);
    await userEvent.click(await screen.findByRole("button", { name: "Generate report" }));
    await waitFor(() => expect(calls("POST", "/business-cases/c1/reports")).toHaveLength(1));
    expect(bodyOf("POST", "/business-cases/c1/reports")).toMatchObject({ include_narrative: true, formats: ["json", "md", "pptx", "xlsx", "docx"] });
  });
  it("does not block generation while some proposals are undecided (the report uses accepted items only)", async () => {
    ready([]);
    renderAt("/cases/c1/report");
    expect(await screen.findByRole("button", { name: "Generate report" })).toBeEnabled();
    expect(screen.queryByText(/still need a decision/)).not.toBeInTheDocument();
  });
  it("can generate without the AI narrative", async () => {
    ready([]);
    renderAt("/cases/c1/report");
    await userEvent.click(await screen.findByRole("checkbox", { name: /Include an AI-written narrative/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Generate report" }));
    await waitFor(() => expect(calls("POST", "/business-cases/c1/reports")).toHaveLength(1));
    expect(bodyOf("POST", "/business-cases/c1/reports")).toMatchObject({ include_narrative: false });
  });
  it("offers only the Word, PowerPoint and Excel downloads, a DRAFT label and no finalise button", async () => {
    ready([REPORT()]);
    renderAt("/cases/c1/report");
    expect(await screen.findByRole("button", { name: /Download PowerPoint/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Download Excel/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Download Word/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Download (Markdown|JSON)/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Finalis/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Executive summary/)).toBeInTheDocument();
    expect(screen.getAllByText(/DRAFT/).length).toBeGreaterThan(1);
    expect(screen.getByText(/typed, not verified by login/)).toBeInTheDocument();
  });
  it("approves a draft with a typed name, no login needed", async () => {
    flow({
      "GET /business-cases/c1/analysis": () => json(ANALYSIS()), "GET /business-cases/c1/reports": () => json({ items: [REPORT()] }),
      "GET /business-cases/c1/review-status": () => json(REVIEW({ can_generate_report: true })), "GET /reports/r1": () => json(REPORT()),
      "POST /business-cases/c1/approvals": () => json({ approval: { approver_name: "Fictional Approver" }, report_id: "r1", report_status: "final" }, 201),
    }, confirmed, { counts: { inputs: 5, costs: 2, benefits: 1, assumptions: 0 } });
    renderAt("/cases/c1/report");
    const button = await screen.findByRole("button", { name: "Approve report" });
    expect(button).toBeDisabled(); // a name is required
    await userEvent.type(screen.getByLabelText(/Approver name/), "Fictional Approver");
    await userEvent.click(button);
    await waitFor(() => expect(calls("POST", "/business-cases/c1/approvals")).toHaveLength(1));
    expect(bodyOf("POST", "/business-cases/c1/approvals")).toEqual({ report_id: "r1", approver_name: "Fictional Approver", comment: null });
  });
  it("shows the approver, labelled as not verified, on an approved report and hides the form", async () => {
    const approval = { id: "a1", report_id: "r1", status: "approved", approver_name: "Fictional Approver", comment: null, decided_at: "2026-12-08T10:00:00Z", identity_verified: false, note: "Approver name entered by the user; not verified by login." };
    flow({
      "GET /business-cases/c1/analysis": () => json(ANALYSIS()), "GET /business-cases/c1/reports": () => json({ items: [REPORT({ status: "final" })] }),
      "GET /business-cases/c1/review-status": () => json(REVIEW({ can_generate_report: true, can_deliver_to_client: true, approval })), "GET /reports/r1": () => json(REPORT({ status: "final" })),
    }, confirmed, { counts: { inputs: 5, costs: 2, benefits: 1, assumptions: 0 } });
    renderAt("/cases/c1/report");
    expect(await screen.findByText(/Approved by Fictional Approver on/)).toBeInTheDocument();
    expect(screen.getAllByText("APPROVED").length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Approve report" })).not.toBeInTheDocument();
  });
  it("blocks generation until the financial results are current", async () => {
    flow({ "GET /business-cases/c1/analysis": () => json(ANALYSIS({ stale: true })), "GET /business-cases/c1/reports": () => json({ items: [] }) }, confirmed);
    renderAt("/cases/c1/report");
    expect(await screen.findByText(/Recalculate the financial results/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate report" })).toBeDisabled();
  });
  it("can show the review and sign-off status, which says the approver name is not verified", async () => {
    ready([REPORT()]);
    renderAt("/cases/c1/report");
    await userEvent.click(await screen.findByRole("button", { name: /Show review and sign-off status/ }));
    expect(await screen.findByText("Approval uses a typed name (not verified)")).toBeInTheDocument();
  });
});
