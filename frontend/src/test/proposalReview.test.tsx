import { describe, expect, it } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { baseRoutes, bodyOf, calls, err, installFetch, json, renderAt, route } from "./helpers";

installFetch();

const PROV = { case_id: "c1", import_item_id: null, user_edited: false, created_at: "", updated_at: "", revision: 5 };
const COST = (over: Record<string, unknown> = {}) => ({
  ...PROV, id: "a", name: "Fictional licence", cost_type: "recurring", cost_method: "fixed", category: "licence", amount: "100.00", unit_cost: null, unit_label: null, volume_per_month: null,
  volume_input_key: null, quantity: null, volume_ramp_months: 0, frequency: "monthly", start_month: 1, end_month: null, annual_escalation_rate: "0", uncertainty_low_rate: "0.8", uncertainty_high_rate: "1.3",
  confidence: "medium", evidence_type: "ai_inferred", rationale: "Fictional rationale for the licence", source_type: "agent", status: "proposed", agent_run_id: "run-1",
  source_refs: [{ type: "reference", id: "ref-1", label: "Fictional rate card" }, { type: "document", label: "Fictional brief" }], ...over,
});
const COSTS = [
  COST({ id: "acc", name: "Accepted cost", status: "accepted", source_type: "user", evidence_type: "user_provided" }),
  COST({ id: "b", name: "Sparse proposal", rationale: null, confidence: null, uncertainty_low_rate: null, uncertainty_high_rate: null, source_refs: [], agent_run_id: null }),
  COST(),
];
const ASSUMPTION = { ...PROV, id: "s1", statement: "Fictional adoption assumption", category: "adoption", impact_level: "high", validated: false, linked_entity_type: null, linked_entity_id: null, source_type: "agent", status: "proposed", agent_run_id: "run-2", source_refs: [{ type: "user_note", label: "Kickoff note" }] };
const reviewOk = (id = "a") => ({ items: [COST({ id, status: "accepted" })], revision: 6 });

function setup(over: Record<string, (body: any) => Response> = {}, costs: unknown[] = COSTS) {
  route({
    ...baseRoutes(),
    "GET /business-cases/c1/cost-items": () => json({ items: costs, next_cursor: null }),
    "GET /business-cases/c1/benefit-items": () => json({ items: [], next_cursor: null }),
    "GET /business-cases/c1/assumptions": () => json({ items: [ASSUMPTION], next_cursor: null }),
    "POST /business-cases/c1/cost-items/review": () => json(reviewOk()),
    "POST /business-cases/c1/assumptions/review": () => json({ items: [], revision: 6 }),
    ...over,
  });
}

describe("Proposal Review page", () => {
  it("shows loading then the proposals, proposed rows first", async () => {
    setup();
    renderAt("/review");
    expect(screen.getByText("Loading business case…")).toBeInTheDocument();
    const rows = await screen.findAllByTestId("review-row");
    expect(rows).toHaveLength(3);
    const names = ["Sparse proposal", "Fictional licence", "Accepted cost"]; // proposed rows first, the accepted row last
    rows.forEach((r, i) => expect(within(r).getByText(names[i])).toBeInTheDocument());
    expect(screen.getByRole("tab", { name: /Cost items/ })).toHaveAttribute("aria-selected", "true");
  });

  it("shows an error state", async () => {
    setup({ "GET /business-cases/c1/cost-items": () => err(500, "internal", "cost list failed") });
    renderAt("/review");
    expect(await screen.findByText("Could not load the items")).toBeInTheDocument();
    expect(screen.getByText("cost list failed")).toBeInTheDocument();
  });

  it("shows an empty state when there is nothing to review", async () => {
    setup({}, []);
    renderAt("/review");
    expect(await screen.findByText("Nothing to review")).toBeInTheDocument();
  });

  it("shows the traceability panel, the unverified AI badge and the missing-traceability indicator", async () => {
    setup();
    renderAt("/review");
    const panel = await screen.findByLabelText("Traceability for Fictional licence");
    expect(within(panel).getByText("Fictional rationale for the licence")).toBeInTheDocument();
    expect(within(panel).getByText("0.8× to 1.3× the expected value")).toBeInTheDocument();
    expect(within(panel).getByText("Library reference: Fictional rate card")).toBeInTheDocument();
    expect(within(panel).getByText("document: Fictional brief")).toBeInTheDocument();
    expect(within(panel).getByText("run-1")).toBeInTheDocument();
    expect(screen.getAllByText("Unverified AI estimate - not a quote").length).toBe(2);
    expect(screen.getByText("Missing source / range / rationale / confidence")).toBeInTheDocument();
    // the complete proposal has no missing indicator
    const complete = screen.getAllByTestId("review-row").find((r) => within(r).queryByText("Fictional licence"))!;
    expect(within(complete).queryByText(/Missing/)).not.toBeInTheDocument();
  });

  it("accepts exactly the chosen row and never sends auto_accept", async () => {
    setup();
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Accept Fictional licence" }));
    await waitFor(() => expect(calls("POST", "/cost-items/review")).toHaveLength(1));
    const raw = String(calls("POST", "/cost-items/review")[0][1].body);
    expect(raw).not.toContain("auto_accept");
    expect(JSON.parse(raw)).toEqual({ decisions: [{ id: "a", status: "accepted" }], expected_revision: 5 });
  });

  it("rejects a row explicitly", async () => {
    setup();
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Reject Sparse proposal" }));
    await waitFor(() => expect(calls("POST", "/cost-items/review")).toHaveLength(1));
    expect(bodyOf("POST", "/cost-items/review").decisions).toEqual([{ id: "b", status: "rejected" }]);
  });

  it("accepts selected rows only after a confirmation that shows the count, and has no accept-all shortcut", async () => {
    setup();
    renderAt("/review");
    expect(screen.queryByRole("button", { name: /accept all/i })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByLabelText("Select Fictional licence"));
    await userEvent.click(screen.getByRole("button", { name: "Accept selected (1)" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Accept 1 selected cost item(s)");
    expect(calls("POST", "/cost-items/review")).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(calls("POST", "/cost-items/review")).toHaveLength(1));
    expect(bodyOf("POST", "/cost-items/review").decisions).toEqual([{ id: "a", status: "accepted" }]);
  });

  it("disables the bulk buttons until something is selected", async () => {
    setup();
    renderAt("/review");
    expect(await screen.findByRole("button", { name: "Accept selected (0)" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject selected (0)" })).toBeDisabled();
  });

  it("shows the per-row error the API returns", async () => {
    setup({ "POST /business-cases/c1/cost-items/review": () => err(422, "validation_failed", "1 validation error", [{ severity: "error", code: "required", path: "decisions[0].rationale", message: "rationale is required to accept an AI proposal" }]) });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Accept Sparse proposal" }));
    const row = (await screen.findAllByTestId("review-row")).find((r) => within(r).queryByText("Sparse proposal"))!;
    expect(await within(row).findByText("rationale is required to accept an AI proposal")).toBeInTheDocument();
  });

  it("keeps an edited proposal proposed, and Save and accept edits then accepts", async () => {
    setup({ "PATCH /business-cases/c1/cost-items/a": () => json(COST({ name: "Renamed licence" })) });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Edit Fictional licence" }));
    const name = await screen.findByLabelText(/^Name/);
    await userEvent.clear(name);
    await userEvent.type(name, "Renamed licence");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls("PATCH", "/cost-items/a")).toHaveLength(1));
    expect(bodyOf("PATCH", "/cost-items/a")).toMatchObject({ name: "Renamed licence", expected_revision: 5 });
    expect(calls("POST", "/cost-items/review")).toHaveLength(0); // plain Save never accepts

    await userEvent.click(await screen.findByRole("button", { name: "Edit Fictional licence" }));
    await userEvent.click(await screen.findByRole("button", { name: "Save and accept" }));
    await waitFor(() => expect(calls("POST", "/cost-items/review")).toHaveLength(1));
    expect(bodyOf("POST", "/cost-items/review").decisions).toEqual([{ id: "a", status: "accepted" }]);
  });

  it("reviews assumptions on their own tab", async () => {
    setup();
    renderAt("/review");
    await userEvent.click(await screen.findByRole("tab", { name: /Assumptions/ }));
    const panel = await screen.findByLabelText("Traceability for Fictional adoption assumption");
    expect(within(panel).getByText("user note: Kickoff note")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Accept Fictional adoption assumption" }));
    await waitFor(() => expect(calls("POST", "/assumptions/review")).toHaveLength(1));
    expect(bodyOf("POST", "/assumptions/review").decisions).toEqual([{ id: "s1", status: "accepted" }]);
  });
});
