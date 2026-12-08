import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Lock } from "lucide-react";
import { useCase, useCaseList } from "../lib/queries";
import { setSelectedCaseId, useSettings } from "../lib/settings";
import type { CaseDetail } from "../lib/types";
import { label } from "../lib/format";
import { Button, EmptyState, ErrorState, LoadingBlock } from "./ui";

/** Header dropdown choosing the case that the modelling pages work on. */
export function CaseSelector() {
  const { apiKey, selectedCaseId } = useSettings();
  const list = useCaseList({}, 200);
  if (!apiKey) return <span className="text-sm text-slate-500">Not connected</span>;
  const cases = list.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="flex min-w-0 items-center gap-2">
      <label htmlFor="case-selector" className="hidden text-sm font-medium text-slate-600 sm:block">Working case</label>
      <select id="case-selector" value={cases.some((c) => c.id === selectedCaseId) ? selectedCaseId : ""}
        onChange={(e) => setSelectedCaseId(e.target.value)} disabled={list.isLoading || cases.length === 0}
        className="max-w-[16rem] truncate rounded-lg border-0 py-1.5 pl-3 pr-8 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-brand-500 sm:max-w-sm">
        <option value="">{list.isLoading ? "Loading cases…" : list.isError ? "Cases unavailable" : cases.length ? "Select a business case" : "No cases yet"}</option>
        {cases.map((c) => <option key={c.id} value={c.id}>{c.title}{c.status === "archived" ? " (archived)" : ""}</option>)}
      </select>
    </div>
  );
}

/** Loads the selected case for a modelling page and handles the "no case / loading / error / read-only" states once. */
export function CaseGate({ include, children }: { include?: string; children: (c: CaseDetail, readOnly: boolean) => ReactNode }) {
  const { selectedCaseId } = useSettings();
  const query = useCase(selectedCaseId || undefined, include);
  if (!selectedCaseId) {
    return <EmptyState title="Select a business case" description="Choose a working case in the header, or create one first."
      action={<Link to="/cases"><Button>Go to Business Cases</Button></Link>} />;
  }
  if (query.isLoading) return <LoadingBlock text="Loading business case…" />;
  if (query.isError) {
    const gone = (query.error as { status?: number }).status === 404;
    if (gone) return <EmptyState title="That business case no longer exists" action={<Button onClick={() => setSelectedCaseId("")}>Clear selection</Button>} />;
    return <ErrorState error={query.error} onRetry={() => query.refetch()} title="Could not load the business case" />;
  }
  const c = query.data!;
  const readOnly = c.status === "archived" || c.status === "in_review" || c.status === "approved";
  return (
    <>
      {readOnly && (
        <div role="status" className="mb-4 flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-100 px-4 py-2.5 text-sm text-slate-700">
          <Lock className="h-4 w-4" aria-hidden /> This case is {label(c.status).toLowerCase()} and cannot be edited.
        </div>
      )}
      {children(c, readOnly)}
    </>
  );
}
