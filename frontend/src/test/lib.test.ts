import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { ApiError, buildUrl, request } from "../lib/api";
import { saveSettings } from "../lib/settings";
import { money, percent, label } from "../lib/format";
import { benefitPayload, costPayload, emptyBenefitForm, emptyCostForm, fractionToPercent, percentToFraction, shiftDecimal } from "../lib/payloads";

describe("api client", () => {
  const fetchMock = vi.fn();
  beforeEach(() => { vi.stubGlobal("fetch", fetchMock); fetchMock.mockReset(); });
  afterEach(() => vi.unstubAllGlobals());

  it("sends the key in X-API-Key only, never in the URL", async () => {
    saveSettings({ apiKey: "secret-key", baseUrl: "http://api.test/", actor: "ann" });
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ items: [] }), { status: 200 }));
    await request("GET", "/business-cases", { query: { limit: 1 } });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api.test/api/business-cases?limit=1");
    expect(String(url)).not.toContain("secret-key");
    expect(init.headers["X-API-Key"]).toBe("secret-key");
    expect(init.headers["X-Actor"]).toBeUndefined(); // GET only
  });
  it("sends X-Actor on writes", async () => {
    saveSettings({ apiKey: "k", actor: "ann" });
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await request("DELETE", "/x");
    expect(fetchMock.mock.calls[0][1].headers["X-Actor"]).toBe("ann");
  });
  it("refuses to call without a key", async () => {
    await expect(request("GET", "/x")).rejects.toMatchObject({ code: "client.no_api_key" });
    expect(fetchMock).not.toHaveBeenCalled();
  });
  it("parses backend errors and revision conflicts", async () => {
    saveSettings({ apiKey: "k" });
    const detail = { code: "revision_conflict", message: "stale", issues: [{ severity: "error", code: "x", path: "amount", message: "bad" }], current_revision: 7 };
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail }), { status: 409 }));
    const e = (await request("PATCH", "/x", { body: {} }).catch((x: unknown) => x)) as ApiError;
    expect(e).toBeInstanceOf(ApiError);
    expect(e.isRevisionConflict).toBe(true);
    expect(e.currentRevision).toBe(7);
    expect(e.fieldError("amount")).toBe("bad");
  });
  it("maps network failures to a clear error", async () => {
    saveSettings({ apiKey: "k" });
    fetchMock.mockRejectedValue(new TypeError("fail"));
    await expect(request("GET", "/x")).rejects.toMatchObject({ code: "client.network" });
  });
  it("omits empty query values", () => {
    expect(buildUrl("/a", { q: "", status: undefined, limit: 5 })).toBe("/api/a?limit=5");
  });
});

describe("format", () => {
  it("shows stored fractions as percentages without arithmetic", () => {
    expect(percent("0.700000")).toBe("70%");
    expect(percent("0.0825")).toBe("8.25%");
    expect(percent(null)).toBe("—");
  });
  it("formats decimal strings as money and labels", () => {
    expect(money("3000.00", "EUR")).toContain("3,000");
    expect(money(null, "EUR")).toBe("—");
    expect(label("volume_x_unit")).toBe("Volume × unit cost");
    expect(label(null)).toBe("—");
  });
});

describe("decimal shifting", () => {
  it.each([["5", -2, "0.05"], ["8.25", -2, "0.0825"], ["100", -2, "1"], ["0.7", 2, "70"], ["0.0825", 2, "8.25"], ["0", -2, "0"]] as const)(
    "%s shifted %i -> %s", (v, n, out) => expect(shiftDecimal(v, n)).toBe(out));
  it("round-trips percent and fraction", () => {
    expect(percentToFraction("12.5")).toBe("0.125");
    expect(fractionToPercent("0.125")).toBe("12.5");
  });
  it("leaves non-numeric text for the backend to reject", () => expect(shiftDecimal("abc", -2)).toBe("abc"));
});

describe("payload builders", () => {
  it("fixed one-time cost clears variable and recurring fields", () => {
    const p = costPayload({ ...emptyCostForm(), name: " Setup ", cost_type: "one_time", amount: "5000", unit_cost: "9", frequency: "monthly", end_month: "4" });
    expect(p).toMatchObject({ name: "Setup", amount: "5000", unit_cost: null, frequency: null, end_month: null, quantity: null });
  });
  it("recurring variable cost uses monthly frequency and the chosen volume driver", () => {
    const p = costPayload({ ...emptyCostForm(), name: "LLM", cost_method: "volume_x_unit", unit_cost: "0.02", driver: "input", volume_input_key: "invoices", frequency: "annual" });
    expect(p).toMatchObject({ amount: null, unit_cost: "0.02", volume_input_key: "invoices", volume_per_month: null, frequency: "monthly" });
  });
  it("converts escalation percent to a fraction string", () => {
    expect(costPayload({ ...emptyCostForm(), name: "a", amount: "1", escalationPct: "3" }).annual_escalation_rate).toBe("0.03");
  });
  it("benefit realisation percent becomes a fraction; fixed method clears volume fields", () => {
    const p = benefitPayload({ ...emptyBenefitForm(), name: "b", calc_method: "fixed_monthly", fixed_monthly_amount: "100", realisationPct: "70", volume_per_month: "5" });
    expect(p).toMatchObject({ realisation_rate: "0.7", fixed_monthly_amount: "100", volume_per_month: null, value_per_unit: null });
  });
  it("document reference becomes a source_ref", () => {
    expect(costPayload({ ...emptyCostForm(), name: "a", amount: "1", docRef: "Quote 12" }).source_refs).toEqual([{ type: "document", label: "Quote 12" }]);
  });
});
