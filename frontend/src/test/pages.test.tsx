import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { queryClient } from "../lib/queries";
import { saveSettings } from "../lib/settings";
import { App } from "../App";
import { MutationError } from "../components/ui";
import { ApiError } from "../lib/api";

const fetchMock = vi.fn();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
function renderAt(path: string) {
  return render(<QueryClientProvider client={queryClient()}><MemoryRouter initialEntries={[path]}><App /></MemoryRouter></QueryClientProvider>);
}
beforeEach(() => { vi.stubGlobal("fetch", fetchMock); fetchMock.mockReset(); });
afterEach(() => vi.unstubAllGlobals());

describe("Settings", () => {
  it("stores the API key in sessionStorage only", async () => {
    renderAt("/settings");
    await userEvent.type(screen.getByLabelText("API key"), "abc123");
    await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
    expect(sessionStorage.getItem("poc6.apiKey")).toBe("abc123");
    expect(JSON.stringify({ ...localStorage })).not.toContain("abc123");
  });
  it("masks the key by default and can reveal it", async () => {
    renderAt("/settings");
    const input = screen.getByLabelText("API key");
    expect(input).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: "Show API key" }));
    expect(input).toHaveAttribute("type", "text");
  });
  it("reports a rejected key from the connection test", async () => {
    fetchMock.mockImplementation((url: string) => Promise.resolve(url.includes("health") ? json({ status: "ok" })
      : json({ detail: { code: "unauthorized", message: "Invalid API key" } }, 401)));
    renderAt("/settings");
    await userEvent.type(screen.getByLabelText("API key"), "bad");
    await userEvent.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByText("Not authorised")).toBeInTheDocument();
  });
});

describe("Business Cases", () => {
  beforeEach(() => saveSettings({ apiKey: "k" }));
  it("shows the empty state", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({ items: [], next_cursor: null })));
    renderAt("/cases");
    expect(await screen.findByText("No business cases yet")).toBeInTheDocument();
  });
  it("lists cases from the API", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({ items: [{ id: "1", title: "Invoice automation", mode: "independent", status: "draft", revision: 1, currency: "EUR", updated_at: "2026-01-01T00:00:00Z", headline: null }], next_cursor: null })));
    renderAt("/cases");
    expect(await screen.findByText("Invoice automation")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Invoice automation" })).toHaveAttribute("href", "/cases/1");
  });
  it("shows an error state with retry", async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({ detail: { code: "internal", message: "boom" } }, 500)));
    renderAt("/cases");
    expect(await screen.findByText("Could not load business cases")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("boom")).toBeInTheDocument());
  });
  it("tells the user to configure a key when none is set", async () => {
    sessionStorage.clear();
    renderAt("/cases");
    expect(await screen.findByText(/No API key is configured/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("MutationError", () => {
  it("explains a revision conflict", () => {
    render(<MutationError error={new ApiError(409, "revision_conflict", "stale", [], 9)} />);
    expect(screen.getByRole("alert")).toHaveTextContent("now at revision 9");
  });
});
