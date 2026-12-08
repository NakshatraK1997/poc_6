import { useState } from "react";
import { Link } from "react-router-dom";
import { Plus, Search } from "lucide-react";
import { useCaseList } from "../lib/queries";
import { CASE_MODES, CASE_STATUSES } from "../lib/types";
import { dateTime, label } from "../lib/format";
import { Button, EmptyState, ErrorState, LoadingBlock, PageHeader, StatusBadge, Table, Td, Th } from "../components/ui";

export function BusinessCases() {
  const [status, setStatus] = useState("");
  const [mode, setMode] = useState("");
  const [q, setQ] = useState("");
  const list = useCaseList({ status, mode, q: q.trim() });
  const cases = list.data?.pages.flatMap((p) => p.items) ?? [];
  const filtered = !!(status || mode || q.trim());

  return (
    <div>
      <PageHeader title="Business Cases" subtitle="Create, review and manage business cases."
        actions={<Link to="/create"><Button><Plus className="h-4 w-4" />Create business case</Button></Link>} />
      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden />
          <input aria-label="Search by title" placeholder="Search by title" value={q} onChange={(e) => setQ(e.target.value)}
            className="block w-full rounded-lg border-0 py-2 pl-9 pr-3 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-brand-500" />
        </div>
        <select aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-lg border-0 py-2 text-sm ring-1 ring-inset ring-slate-300">
          <option value="">All statuses</option>{CASE_STATUSES.map((s) => <option key={s} value={s}>{label(s)}</option>)}
        </select>
        <select aria-label="Filter by mode" value={mode} onChange={(e) => setMode(e.target.value)} className="rounded-lg border-0 py-2 text-sm ring-1 ring-inset ring-slate-300">
          <option value="">All modes</option>{CASE_MODES.map((m) => <option key={m} value={m}>{label(m)}</option>)}
        </select>
      </div>

      {list.isLoading ? <LoadingBlock text="Loading business cases…" />
        : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} title="Could not load business cases" />
        : cases.length === 0 ? (
          <EmptyState title={filtered ? "No cases match these filters" : "No business cases yet"}
            description={filtered ? "Try clearing the filters." : "Create your first business case to start modelling costs and benefits."}
            action={!filtered ? <Link to="/create"><Button>Create business case</Button></Link> : undefined} />
        ) : (
          <>
            <Table caption="Business cases">
              <thead><tr><Th>Title</Th><Th>Mode</Th><Th>Status</Th><Th>Currency</Th><Th>Updated</Th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {cases.map((c) => (
                  <tr key={c.id} className="hover:bg-slate-50">
                    <Td><Link className="font-medium text-brand-700 hover:underline" to={`/cases/${c.id}`}>{c.title}</Link></Td>
                    <Td>{label(c.mode)}</Td><Td><StatusBadge status={c.status} /></Td><Td>{c.currency}</Td><Td>{dateTime(c.updated_at)}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            {list.hasNextPage && (
              <div className="mt-4 text-center"><Button variant="secondary" loading={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>Load more</Button></div>
            )}
          </>
        )}
    </div>
  );
}
