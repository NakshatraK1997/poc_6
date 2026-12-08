import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import { buildSteps } from "../components/WorkflowStepper";
import type { PipelineRun, ReportOut } from "../lib/types";
import { baseRoutes, CASE, installFetch, json, renderAt, REVIEW, route } from "./helpers";

installFetch();
const status = (steps: ReturnType<typeof buildSteps>) => Object.fromEntries(steps.map((s) => [s.key, s.status]));
const pipeline = (s: string) => [{ id: "p1", status: s }] as unknown as PipelineRun[];
const report = (formats: string[]) => [{ id: "r1", status: "draft", version_no: 1, formats_generated: formats }] as unknown as ReportOut[];
const ANALYSIS = { id: "a1", stale: false } as never;

describe("buildSteps", () => {
  it("lists the seven steps in workflow order with links", () => {
    const steps = buildSteps({});
    expect(steps.map((s) => s.label)).toEqual(["Business Case", "AI Analysis", "Proposal Review", "Financial Analysis", "Scenario Review", "Report Generation", "PowerPoint / Excel download"]);
    expect(steps.map((s) => s.to)).toEqual(["/cases", "/pipeline", "/review", "/analysis", "/scenarios", "/reports", "/reports"]);
  });
  it("marks a new case as at the first step", () => {
    expect(status(buildSteps({ c: CASE() as never, review: REVIEW() as never, analysis: null, pipelines: [], reports: [] }))).toMatchObject({ case: "current", analysis: "pending", review: "pending", financial: "pending", report: "pending", export: "pending" });
  });
  it("shows a running pipeline as current and a failed one as blocked", () => {
    expect(status(buildSteps({ c: CASE({ scope_summary: "x" }) as never, pipelines: pipeline("awaiting_review") })).analysis).toBe("current");
    expect(status(buildSteps({ c: CASE({ scope_summary: "x" }) as never, pipelines: pipeline("failed") })).analysis).toBe("blocked");
    expect(status(buildSteps({ c: CASE({ scope_summary: "x" }) as never, pipelines: pipeline("succeeded") })).analysis).toBe("done");
  });
  it("makes pending proposals the current step", () => {
    const review = REVIEW({ pending: { cost_items: 2, benefit_items: 0, assumptions: 0, risks: 1, scenarios: 0 } }) as never;
    const s = status(buildSteps({ c: CASE() as never, review, analysis: ANALYSIS }));
    expect(s.review).toBe("current");
    expect(s.scenarios).toBe("current");
  });
  it("marks a stale analysis as current and blocks the report", () => {
    const s = status(buildSteps({ c: CASE() as never, review: REVIEW() as never, analysis: { id: "a1", stale: true } as never }));
    expect(s.financial).toBe("current");
    expect(s.report).toBe("blocked");
  });
  it("is done through to export once a report with pptx exists", () => {
    const review = REVIEW({ can_generate_report: true, stages: [{ key: "item_review", state: "done" }] }) as never;
    const s = status(buildSteps({ c: CASE({ scope_summary: "x" }) as never, review, analysis: ANALYSIS, pipelines: pipeline("succeeded"), reports: report(["md", "pptx"]) }));
    expect(s).toMatchObject({ case: "done", analysis: "done", review: "done", financial: "done", scenarios: "done", report: "done", export: "done" });
    expect(status(buildSteps({ review, analysis: ANALYSIS, reports: report(["md", "json"]) })).export).toBe("current");
    expect(status(buildSteps({ review, analysis: ANALYSIS })).report).toBe("current");
  });
});

describe("WorkflowStepper on a workflow page", () => {
  it("renders the steps with status text and links", async () => {
    route({ ...baseRoutes({ case: { scope_summary: "Fictional scope" } }), "GET /business-cases/c1/pipeline-runs": () => json({ items: [{ id: "p1", status: "failed", plan: [], agents: [] }] }) });
    renderAt("/analysis");
    const nav = await screen.findByRole("navigation", { name: "Workflow" });
    const items = await within(nav).findAllByRole("listitem");
    expect(items).toHaveLength(7);
    expect(within(nav).getByRole("link", { name: "2. AI Analysis" })).toHaveAttribute("href", "/pipeline");
    await within(nav).findByText("Blocked");
    expect(items[0]).toHaveAttribute("data-status", "done");
  });
});
