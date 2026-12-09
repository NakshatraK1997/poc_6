import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import { baseRoutes, err, fetchMock, installFetch, json, renderAt, REVIEW, route } from "./helpers";

installFetch();
const approvalCalls = () => fetchMock.mock.calls.filter(([u, i]) => String(u).includes("/approvals") && (i?.method ?? "GET") !== "GET");

describe("Review & sign-off page", () => {
  it("shows loading, the typed-name notice, pending counts and the stages", async () => {
    route({ ...baseRoutes({ review: { pending: { cost_items: 2, benefit_items: 0, assumptions: 1, risks: 0, scenarios: 3 } } }), "GET /approvals/authority": () => json(REVIEW().authority) });
    renderAt("/signoff");
    expect(screen.getByText("Loading business case…")).toBeInTheDocument();
    expect(await screen.findByText("Approval uses a typed name (not verified)")).toBeInTheDocument();
    expect(screen.getByText("Fictional reason: the approver name is typed, not verified.", { selector: "p" })).toBeInTheDocument();
    expect(screen.getByText("Individual authentication for every user")).toBeInTheDocument();
    const rows = screen.getAllByTestId("stage-row");
    const byLabel = (t: string) => rows.find((r) => within(r).queryByText(t))!;
    expect(within(byLabel("Baseline validated by client finance")).getByText("Not recorded in this tool.")).toBeInTheDocument();
    expect(within(byLabel("Final sign-off before client delivery")).getByText("Pending")).toBeInTheDocument();
    expect(within(byLabel("Scope confirmed")).getByText("Done")).toBeInTheDocument();
    expect(screen.getByText("Scenarios").nextElementSibling).toHaveTextContent("3");
    expect(screen.getByText("Exports are drafts for internal review.")).toBeInTheDocument();
  });

  it("shows who approved when the report is signed off, labelled as not verified", async () => {
    const approval = { id: "a1", report_id: "r1", status: "approved", approver_name: "Fictional Approver", comment: null, decided_at: "2026-12-08T10:00:00Z", identity_verified: false, note: "Approver name entered by the user; not verified by login." };
    route({ ...baseRoutes(), "GET /business-cases/c1/review-status": () => json(REVIEW({ approval, can_deliver_to_client: true })) });
    renderAt("/signoff");
    expect(await screen.findByText(/Approved by Fictional Approver\./)).toBeInTheDocument();
    expect(screen.getAllByText(/not verified by login/).length).toBeGreaterThan(0);
  });

  it("does not record anything itself: approving happens on the report in step 5", async () => {
    route({ ...baseRoutes(), "GET /approvals/authority": () => json(REVIEW().authority) });
    renderAt("/signoff");
    expect(await screen.findByText(/use "Approve report"/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve/ })).not.toBeInTheDocument();
    expect(approvalCalls()).toHaveLength(0);
    expect(fetchMock.mock.calls.some(([, i]) => i?.method === "POST")).toBe(false);
  });

  it("shows an error state", async () => {
    route({ ...baseRoutes(), "GET /business-cases/c1/review-status": () => err(500, "internal", "status failed") });
    renderAt("/signoff");
    expect(await screen.findByText("Could not load the review status")).toBeInTheDocument();
  });

  it("falls back to the authority in the review status if the authority call fails", async () => {
    route({ ...baseRoutes(), "GET /approvals/authority": () => err(500, "internal", "nope") });
    renderAt("/signoff");
    expect(await screen.findByText("Approval uses a typed name (not verified)")).toBeInTheDocument();
  });
});
