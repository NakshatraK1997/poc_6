import { describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { baseRoutes, bodyOf, calls, err, installFetch, json, renderAt, REVIEW, route } from "./helpers";

installFetch();

const ANALYSIS = { id: "a1", case_id: "c1", case_revision: 5, engine_version: "1", analysis_scope: "combined", stale: false, warnings: [], sensitivity: [], scenarios: [], created_at: "", config: { currency: "EUR", horizon_months: 36, discount_rate_annual: null } };
const REPORT = (over: Record<string, unknown> = {}) => ({
  id: "r1", case_id: "c1", version_no: 1, status: "draft", stage: null, error: null, case_revision: 5, analysis_id: "a1", formats_generated: ["md", "json", "pptx", "xlsx"],
  started_at: null, finished_at: null, created_at: "2026-01-01T00:00:00Z", case_changed: false, ...over,
});
const setup = (extra: Record<string, any> = {}) => route({ ...baseRoutes(), "GET /business-cases/c1/analysis": () => json(ANALYSIS), "GET /business-cases/c1/reports": () => json({ items: [REPORT()] }), "GET /reports/r1": () => json(REPORT()), ...extra });

describe("Reports page: PowerPoint and Excel", () => {
  it("requests pptx and xlsx when they are ticked", async () => {
    setup({ "POST /business-cases/c1/reports": () => json({ id: "r1", status: "queued" }, 202) });
    renderAt("/reports");
    await userEvent.click(await screen.findByLabelText("PowerPoint (.pptx)"));
    await userEvent.click(screen.getByLabelText("Excel (.xlsx)"));
    await userEvent.click(screen.getByRole("button", { name: "Generate report" }));
    await waitFor(() => expect(calls("POST", "/reports")).toHaveLength(1));
    expect(bodyOf("POST", "/reports")).toEqual({ include_narrative: true, formats: ["md", "json", "pptx", "xlsx"], expected_revision: 5 });
  });

  it("does not request pptx/xlsx by default and needs at least one format", async () => {
    setup();
    renderAt("/reports");
    expect(await screen.findByLabelText("PowerPoint (.pptx)")).not.toBeChecked();
    expect(screen.getByLabelText("Excel (.xlsx)")).not.toBeChecked();
    await userEvent.click(screen.getByLabelText("Markdown"));
    await userEvent.click(screen.getByLabelText("JSON"));
    expect(screen.getByText("Choose at least one format.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate report" })).toBeDisabled();
  });

  it("offers a download button per generated format, labelled as a draft for internal review", async () => {
    setup({ "GET /business-cases/c1/review-status": () => json(REVIEW({ can_deliver_to_client: false })) });
    renderAt("/reports");
    expect(await screen.findByRole("button", { name: "Download PowerPoint (.pptx)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download Excel (.xlsx)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download Markdown" })).toBeInTheDocument();
    const notes = await screen.findAllByRole("note");
    expect(notes.some((n) => n.textContent?.includes("Draft for internal review - not approved for client delivery") && n.textContent.includes("Exports are drafts for internal review."))).toBe(true);
  });

  it("downloads a binary file as a Blob with the server's file name", async () => {
    const createUrl = vi.fn(() => "blob:fake");
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() }));
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    let name = "";
    setup({ "GET /reports/r1/download": () => new Response(new Uint8Array([80, 75, 3, 4, 0, 255]), { status: 200, headers: { "Content-Disposition": 'attachment; filename="business-case-v1.pptx"', "Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation" } }) });
    renderAt("/reports");
    const button = await screen.findByRole("button", { name: "Download PowerPoint (.pptx)" });
    click.mockImplementation(function (this: HTMLAnchorElement) { name = this.download; });
    await userEvent.click(button);
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(String(calls("GET", "/download")[0][0])).toContain("format=pptx");
    const blob = createUrl.mock.calls[0] as unknown as [Blob];
    expect(blob[0].type).toBe("application/vnd.openxmlformats-officedocument.presentationml.presentation");
    expect(blob[0].size).toBe(6);
    expect(name).toBe("business-case-v1.pptx");
    click.mockRestore();
  });

  it("shows the backend error when a format is not available", async () => {
    setup({ "GET /reports/r1/download": () => err(422, "format_not_generated", "format 'xlsx' was not generated for this report") });
    renderAt("/reports");
    await userEvent.click(await screen.findByRole("button", { name: "Download Excel (.xlsx)" }));
    expect(await screen.findByText("format 'xlsx' was not generated for this report")).toBeInTheDocument();
  });
});
