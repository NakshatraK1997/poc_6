import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { baseRoutes, err, fetchMock, installFetch, json, renderAt, REVIEW, route } from "./helpers";

installFetch();
const approvalCalls = () => fetchMock.mock.calls.filter(([u, i]) => String(u).includes("/approvals") && (i?.method ?? "GET") !== "GET");

describe("Review & sign-off page", () => {
  it("shows loading, the authority limitation, pending counts and the stages with blocked ones", async () => {
    route({ ...baseRoutes({ review: { pending: { cost_items: 2, benefit_items: 0, assumptions: 1, risks: 0, scenarios: 3 } } }), "GET /approvals/authority": () => json(REVIEW().authority) });
    renderAt("/signoff");
    expect(screen.getByText("Loading business case…")).toBeInTheDocument();
    expect(await screen.findByText("Approval is not available")).toBeInTheDocument();
    expect(screen.getByText("Fictional reason: one shared key identifies nobody.", { selector: "p" })).toBeInTheDocument();
    expect(screen.getByText("Individual authentication for every user")).toBeInTheDocument();
    const rows = screen.getAllByTestId("stage-row");
    const byLabel = (t: string) => rows.find((r) => within(r).queryByText(t))!;
    expect(within(byLabel("Baseline validated by client finance")).getByText("Blocked")).toBeInTheDocument();
    expect(within(byLabel("Baseline validated by client finance")).getByText("Cannot be recorded: no verified client identity.")).toBeInTheDocument();
    expect(within(byLabel("Final sign-off before client delivery")).getByText("Blocked")).toBeInTheDocument();
    expect(within(byLabel("Scope confirmed")).getByText("Done")).toBeInTheDocument();
    expect(screen.getByText("Scenarios").nextElementSibling).toHaveTextContent("3");
    expect(screen.getByText("Exports are drafts for internal review.")).toBeInTheDocument();
  });

  it("shows the two sign-off stages as blocked even if the server reported another state", async () => {
    const review = REVIEW();
    review.stages = review.stages.map((s) => (s.key === "final_signoff" || s.key === "baseline_validation" ? { ...s, state: "done" } : s));
    route({ ...baseRoutes(), "GET /business-cases/c1/review-status": () => json(review) });
    renderAt("/signoff");
    await screen.findByText("Approval is not available");
    expect(screen.getAllByTestId("stage-row").filter((r) => r.getAttribute("data-state") === "blocked")).toHaveLength(2);
  });

  it("only offers a disabled approve button and never calls the approvals API", async () => {
    route({ ...baseRoutes(), "GET /approvals/authority": () => json(REVIEW().authority) });
    renderAt("/signoff");
    const button = await screen.findByRole("button", { name: /Approve \(unavailable\)/ });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(/individual sign-in does not exist yet/);
    await userEvent.click(button);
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
    expect(await screen.findByText("Approval is not available")).toBeInTheDocument();
  });
});
