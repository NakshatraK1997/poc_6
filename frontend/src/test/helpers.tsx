import { vi, beforeEach, afterEach } from "vitest";
import { render } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { queryClient } from "../lib/queries";
import { saveSettings } from "../lib/settings";
import { App } from "../App";
import { Analysis } from "../pages/Analysis";
import { Assumptions } from "../pages/Assumptions";
import { Benefits } from "../pages/Benefits";
import { Costs } from "../pages/Costs";
import { Libraries } from "../pages/Libraries";
import { Pipeline } from "../pages/Pipeline";
import { Poc4Import } from "../pages/Poc4Import";
import { ProposalReview } from "../pages/ProposalReview";
import { Reports } from "../pages/Reports";
import { ScenarioReview } from "../pages/ScenarioReview";
import { SignOff } from "../pages/SignOff";

// Shared helpers for the workflow page tests. All fixture values are fictional.
export const fetchMock = vi.fn();
export const json = (body: unknown, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers });
export const err = (status: number, code: string, message: string, issues?: unknown[]) => json({ detail: { code, message, ...(issues ? { issues } : {}) } }, status);

export type Handler = (body: any, url: URL) => Response | Promise<Response>;
/** Routes "METHOD /path" (no /api prefix, no query) to a handler; unmatched calls answer 500 "unrouted" so tests fail loudly. */
export function route(table: Record<string, Handler>) {
  fetchMock.mockImplementation((u: string, init?: RequestInit) => {
    const url = new URL(u, "http://x");
    const key = `${init?.method ?? "GET"} ${url.pathname.replace(/^\/api/, "")}`;
    const h = table[key];
    if (!h) return Promise.resolve(err(500, "unrouted", `no route for ${key}`));
    return Promise.resolve(h(typeof init?.body === "string" ? JSON.parse(init.body) : undefined, url)); // multipart (FormData) bodies are inspected through fetchMock.mock.calls
  });
}
export const calls = (method: string, path: string) => fetchMock.mock.calls.filter(([u, i]) => (i?.method ?? "GET") === method && new URL(u, "http://x").pathname.endsWith(path));
export const bodyOf = (method: string, path: string, n = 0) => JSON.parse(String(calls(method, path)[n][1].body));

/** The page components that the five-stage workflow embeds. They no longer have routes of their own (the app redirects old URLs),
 * so their tests render them directly at their former paths. */
const PAGES: Record<string, () => React.ReactElement> = {
  "/pipeline": () => <Pipeline />, "/review": () => <ProposalReview />, "/analysis": () => <Analysis />, "/scenarios": () => <ScenarioReview />,
  "/reports": () => <Reports />, "/signoff": () => <SignOff />, "/libraries": () => <Libraries />, "/costs": () => <Costs />, "/benefits": () => <Benefits />,
  "/assumptions": () => <Assumptions />, "/import": () => <Poc4Import />,
};
export function renderApp(path: string) {
  return render(<QueryClientProvider client={queryClient()}><MemoryRouter initialEntries={[path]}><App /></MemoryRouter></QueryClientProvider>);
}
export function renderAt(path: string) {
  const page = PAGES[path];
  if (page) return render(<QueryClientProvider client={queryClient()}><MemoryRouter initialEntries={[path]}><Routes><Route path="*" element={page()} /></Routes></MemoryRouter></QueryClientProvider>);
  return render(<QueryClientProvider client={queryClient()}><MemoryRouter initialEntries={[path]}><App /></MemoryRouter></QueryClientProvider>);
}
export function installFetch() {
  beforeEach(() => { vi.stubGlobal("fetch", fetchMock); fetchMock.mockReset(); saveSettings({ apiKey: "k" }); localStorage.setItem("poc6.selectedCase", "c1"); });
  afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });
}

export const CASE = (over: Record<string, unknown> = {}) => ({
  id: "c1", title: "Fictional invoice case", mode: "integrated", status: "modelled", revision: 5, currency: "EUR", horizon_months: 36, discount_rate_annual: null,
  counts: { inputs: 0, costs: 0, benefits: 0, assumptions: 0 }, scenarios: [], scope_summary: null, created_at: "", updated_at: "", ...over,
});
export const REVIEW = (over: Record<string, unknown> = {}) => ({
  case_id: "c1", case_status: "modelled", revision: 5,
  authority: { authentication: "shared_api_key", individual_identity_verified: false, approval_enabled: false, reason: "Fictional reason: one shared key identifies nobody.", required_to_enable: ["Individual authentication for every user"] },
  pending: { cost_items: 0, benefit_items: 0, assumptions: 0, risks: 0, scenarios: 0 },
  stages: [
    { key: "scope_review", label: "Scope confirmed", owner_role: "Consultant", state: "done", detail: "Scope summary is recorded." },
    { key: "item_review", label: "Proposals reviewed", owner_role: "Consultant", state: "pending", detail: "No items accepted yet." },
    { key: "baseline_validation", label: "Baseline validated by client finance", owner_role: "Client finance", state: "blocked", detail: "Cannot be recorded: no verified client identity." },
    { key: "final_signoff", label: "Final sign-off before client delivery", owner_role: "Approver", state: "blocked", detail: "Fictional reason: one shared key identifies nobody." },
  ],
  can_generate_report: false, can_deliver_to_client: false, delivery_notice: "Exports are drafts for internal review.", ...over,
});
/** Routes every read the workflow stepper makes, so page tests only add what they care about. */
export const baseRoutes = (over: { case?: Record<string, unknown>; review?: Record<string, unknown> } = {}): Record<string, Handler> => ({
  "GET /business-cases": () => json({ items: [], next_cursor: null }),
  "GET /business-cases/c1": () => json(CASE(over.case)),
  "GET /business-cases/c1/review-status": () => json(REVIEW(over.review)),
  "GET /business-cases/c1/analysis": () => err(404, "not_found", "Analysis not found"),
  "GET /business-cases/c1/pipeline-runs": () => json({ items: [], next_cursor: null }),
  "GET /business-cases/c1/agent-runs": () => json({ items: [], next_cursor: null }),
  "GET /business-cases/c1/reports": () => json({ items: [] }),
});
