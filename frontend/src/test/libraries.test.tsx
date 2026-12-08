import { beforeEach, describe, expect, it } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { bodyOf, calls, err, fetchMock, installFetch, json, route, renderAt } from "./helpers";

installFetch();
// Editing controls are for administrators only (Settings > Administrator); the tests below that edit turn them on.
beforeEach(() => localStorage.setItem("poc6.adminTools", "true"));

const KEYS = ["dev_rate_card", "cloud_pricing", "llm_pricing", "support_maintenance", "productivity_benchmark", "time_saving", "error_reduction", "revenue_improvement"];
const LIBS = { items: KEYS.map((k) => ({ library: k, agent: "x", title: `Title of ${k}`, unit_hint: "", active: k === "dev_rate_card" ? 1 : 0, verified: 0 })), notice: "Libraries ship empty. Fictional notice." };
const ROW = (over: Record<string, unknown> = {}) => ({
  id: "ref1", library: "dev_rate_card", name: "Fictional senior rate", description: null, industry: "Fictional industry", region: "Nowhere", unit: "per day", currency: "EUR",
  value_low: "100", value_expected: "120.50", value_high: "150", attributes: {}, source_name: "Fictional rate survey", source_url: "https://example.test/survey", source_reference: "Table 4",
  source_date: "2026-01-15", assumptions: "Fictional assumptions", confidence: "medium", verification_status: "unverified", verified_by: null, verified_at: null, active: true,
  agent: "cost_modeller", verified_by_is_unverified_actor: true, created_by: null, updated_by: null, created_at: "", updated_at: "", ...over,
});
const base = (rows: unknown[] = [ROW()], extra: Record<string, any> = {}) => route({
  "GET /reference-data/libraries": () => json(LIBS), "GET /reference-data": () => json({ items: rows, total: rows.length }), ...extra,
});
const fill = async (label: RegExp, value: string) => { const el = await screen.findByLabelText(label); await userEvent.clear(el); await userEvent.type(el, value); };

describe("Libraries page", () => {
  it("lists the eight libraries in two groups with counts", async () => {
    base([]);
    renderAt("/libraries");
    expect(screen.getByText("Loading libraries…")).toBeInTheDocument();
    expect(await screen.findByText("Libraries ship empty. Fictional notice.")).toBeInTheDocument();
    expect(screen.getByText("Cost Modeller")).toBeInTheDocument();
    expect(screen.getByText("Benefit Modeller")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { pressed: false }).length + screen.getAllByRole("button", { pressed: true }).length).toBeGreaterThanOrEqual(8);
    expect(screen.getByText("1 active · 0 verified")).toBeInTheDocument();
  });

  it("shows the no-data-shipped empty state", async () => {
    base([]);
    renderAt("/libraries");
    expect(await screen.findByText("No data is shipped with the application. Add values only from a source you can cite.")).toBeInTheDocument();
  });

  it("shows an error state", async () => {
    route({ "GET /reference-data/libraries": () => err(500, "internal", "libraries down"), "GET /reference-data": () => json({ items: [], total: 0 }) });
    renderAt("/libraries");
    expect(await screen.findByText("Could not load the libraries")).toBeInTheDocument();
  });

  it("renders source details, an http link, the unauthenticated verifier note and the filters in the request", async () => {
    base([ROW(), ROW({ id: "ref2", name: "Verified one", verification_status: "verified", verified_by: "Fictional Person", source_url: "javascript:alert(1)" })]);
    renderAt("/libraries");
    const rows = await screen.findAllByTestId("reference-row");
    expect(within(rows[0]).getByText("100 / 120.50 / 150")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("link", { name: "Source link" })).toHaveAttribute("href", "https://example.test/survey");
    expect(within(rows[1]).queryByRole("link")).not.toBeInTheDocument(); // unsafe URL is not rendered as a link
    expect(within(rows[1]).getByText(/by Fictional Person \(name is not authenticated\)/)).toBeInTheDocument();
    const first = new URL(fetchMock.mock.calls.map(([u]) => String(u)).find((u) => u.includes("/reference-data?") && u.includes("library=dev_rate_card"))!, "http://x");
    expect(first.searchParams.get("library")).toBe("dev_rate_card");
    expect(first.searchParams.get("active")).toBe("true");
  });

  it("validates required source, assumptions and the low <= expected <= high range before sending anything", async () => {
    base([]);
    renderAt("/libraries");
    await userEvent.click((await screen.findAllByRole("button", { name: "Add value" }))[0]);
    await fill(/^Name/, "Fictional rate");
    await fill(/^Unit/, "per day");
    await fill(/^Currency/, "EUR");
    await fill(/^Low value/, "200");
    await fill(/^Expected value/, "100");
    await fill(/^High value/, "50");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/A source name is required/)).toBeInTheDocument();
    expect(screen.getByText("Assumptions are required.")).toBeInTheDocument();
    expect(screen.getByText("Confidence is required.")).toBeInTheDocument();
    expect(screen.getByText("Low must not be greater than expected.")).toBeInTheDocument();
    expect(screen.getByText("Expected must not be greater than high.")).toBeInTheDocument();
    expect(calls("POST", "/reference-data")).toHaveLength(0);
  });

  it("requires a currency for cost libraries and rejects negative numbers", async () => {
    base([]);
    renderAt("/libraries");
    await userEvent.click((await screen.findAllByRole("button", { name: "Add value" }))[0]);
    await fill(/^Low value/, "-1");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/3-letter currency code is required/)).toBeInTheDocument();
    expect(screen.getAllByText("Enter a number of 0 or more.").length).toBeGreaterThan(0);
  });

  it("creates a value with the full payload", async () => {
    base([], { "POST /reference-data": () => json(ROW(), 201) });
    renderAt("/libraries");
    await userEvent.click((await screen.findAllByRole("button", { name: "Add value" }))[0]);
    await fill(/^Name/, "Fictional senior rate");
    await fill(/^Unit/, "per day");
    await fill(/^Currency/, "eur");
    await userEvent.selectOptions(screen.getByLabelText(/^Confidence/), "medium");
    await fill(/^Low value/, "100");
    await fill(/^Expected value/, "120.50");
    await fill(/^High value/, "150");
    await fill(/^Source name/, "Fictional rate survey");
    await fill(/^Source reference/, "Table 4");
    await fill(/^Source link/, "https://example.test/survey");
    await fill(/^Source date/, "2026-01-15");
    await fill(/^Industry/, "Fictional industry");
    await fill(/^Region/, "Nowhere");
    await fill(/^Assumptions/, "Fictional assumptions");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls("POST", "/reference-data")).toHaveLength(1));
    expect(bodyOf("POST", "/reference-data")).toEqual({
      library: "dev_rate_card", name: "Fictional senior rate", unit: "per day", currency: "EUR", value_low: "100", value_expected: "120.50", value_high: "150",
      source_name: "Fictional rate survey", source_reference: "Table 4", source_url: "https://example.test/survey", source_date: "2026-01-15",
      assumptions: "Fictional assumptions", confidence: "medium", industry: "Fictional industry", region: "Nowhere", attributes: {},
    });
  }, 30000);

  it("asks for the LLM token direction and sends it as an attribute", async () => {
    base([], { "POST /reference-data": () => json(ROW({ library: "llm_pricing" }), 201) });
    renderAt("/libraries");
    await userEvent.click(await screen.findByRole("button", { name: /Title of llm_pricing/ }));
    await userEvent.click((await screen.findAllByRole("button", { name: "Add value" }))[0]);
    expect(screen.getByLabelText(/^Token direction/)).toBeInTheDocument();
    await fill(/^Name/, "Fictional model input"); await fill(/^Unit/, "per 1,000,000 tokens"); await fill(/^Currency/, "USD");
    await userEvent.selectOptions(screen.getByLabelText(/^Confidence/), "high");
    await fill(/^Low value/, "1"); await fill(/^Expected value/, "2"); await fill(/^High value/, "3");
    await fill(/^Source name/, "Fictional price list"); await fill(/^Assumptions/, "list price");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Choose input or output tokens.")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText(/^Token direction/), "input");
    await fill(/^Provider/, "Fictional provider");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls("POST", "/reference-data")).toHaveLength(1));
    expect(bodyOf("POST", "/reference-data")).toMatchObject({ library: "llm_pricing", attributes: { token_direction: "input", provider: "Fictional provider" } });
  }, 30000);

  it("shows a server conflict such as a duplicate", async () => {
    base([], { "POST /reference-data": () => err(409, "reference.duplicate", "A value with this name already exists") });
    renderAt("/libraries");
    await userEvent.click((await screen.findAllByRole("button", { name: "Add value" }))[0]);
    await fill(/^Name/, "N"); await fill(/^Unit/, "u"); await fill(/^Currency/, "EUR");
    await userEvent.selectOptions(screen.getByLabelText(/^Confidence/), "low");
    await fill(/^Low value/, "1"); await fill(/^Expected value/, "1"); await fill(/^High value/, "1");
    await fill(/^Source name/, "S"); await fill(/^Assumptions/, "A");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("A value with this name already exists")).toBeInTheDocument();
  });

  it("explains that verifying needs an actor name and does not call the API", async () => {
    base();
    renderAt("/libraries");
    await userEvent.click(await screen.findByRole("button", { name: "Verify Fictional senior rate" }));
    expect(await screen.findByText(/your name is needed/)).toBeInTheDocument();
    expect(within(screen.getByRole("alert")).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
    expect(calls("POST", "/verification")).toHaveLength(0);
  });

  it("verifies with the actor name from Settings and shows the server's actor.required answer", async () => {
    localStorage.setItem("poc6.actor", "Fictional Person");
    base([ROW()], { "POST /reference-data/ref1/verification": () => json(ROW({ verification_status: "verified", verified_by: "Fictional Person" })) });
    renderAt("/libraries");
    await userEvent.click(await screen.findByRole("button", { name: "Verify Fictional senior rate" }));
    await waitFor(() => expect(calls("POST", "/verification")).toHaveLength(1));
    expect(bodyOf("POST", "/verification")).toEqual({ verified: true });
    expect(calls("POST", "/verification")[0][1].headers["X-Actor"]).toBe("Fictional Person");
  });

  it("maps a server actor.required error to the same helpful message", async () => {
    localStorage.setItem("poc6.actor", "x");
    base([ROW()], { "POST /reference-data/ref1/verification": () => err(422, "actor.required", "X-Actor is required") });
    renderAt("/libraries");
    await userEvent.click(await screen.findByRole("button", { name: "Verify Fictional senior rate" }));
    expect(await screen.findByText(/your name is needed/)).toBeInTheDocument();
  });

  it("retires and reactivates with PATCH active", async () => {
    base([ROW()], { "PATCH /reference-data/ref1": () => json(ROW({ active: false })) });
    renderAt("/libraries");
    await userEvent.click(await screen.findByRole("button", { name: "Retire Fictional senior rate" }));
    await waitFor(() => expect(calls("PATCH", "/reference-data/ref1")).toHaveLength(1));
    expect(bodyOf("PATCH", "/reference-data/ref1")).toEqual({ active: false });
  });

  it("imports pasted JSON all-or-nothing and shows the server error", async () => {
    base([], { "POST /reference-data/import": () => err(422, "validation_failed", "items[1].source_name: required") });
    renderAt("/libraries");
    await userEvent.click(await screen.findByRole("button", { name: /Import JSON/ }));
    await userEvent.click(screen.getByLabelText("JSON"));
    await userEvent.paste("not json");
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByText("That is not valid JSON.")).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("JSON"));
    await userEvent.click(screen.getByLabelText("JSON"));
    await userEvent.paste('{"items":[{"library":"dev_rate_card","name":"x"}]}');
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByText("items[1].source_name: required")).toBeInTheDocument();
    expect(bodyOf("POST", "/import")).toEqual({ items: [{ library: "dev_rate_card", name: "x" }] });
  });


  it("is read-only for ordinary users: no editing controls and no token cost calculator", async () => {
    localStorage.removeItem("poc6.adminTools");
    base([ROW()]);
    renderAt("/libraries");
    expect(await screen.findByText("Fictional senior rate")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add value|Import JSON/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit Fictional|Verify Fictional|Retire Fictional/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/token cost|LLM cost calculator/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Calculate/ })).not.toBeInTheDocument();
  });

  it("does not offer to add values to an empty library when not an administrator", async () => {
    localStorage.removeItem("poc6.adminTools");
    base([]);
    renderAt("/libraries");
    expect(await screen.findByText("This library is empty")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add value" })).not.toBeInTheDocument();
  });
});
