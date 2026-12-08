import { Link } from "react-router-dom";
import { useCaseList } from "../lib/queries";
import { CASE_MODES, CASE_STATUSES } from "../lib/types";
import { dateTime, label } from "../lib/format";
import { Button, Card, EmptyState, ErrorState, LoadingBlock, PageHeader, StatusBadge } from "../components/ui";

/** Counts come from the case list only; no financial figures are shown or computed here. */
export function Dashboard() {
  const list = useCaseList({}, 200);
  const cases = list.data?.pages.flatMap((p) => p.items) ?? [];
  const more = !!list.hasNextPage;
  const count = (f: (c: (typeof cases)[number]) => boolean) => cases.filter(f).length;
  const recent = [...cases].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 8);
  return (
    <div>
      <PageHeader title="Dashboard" subtitle="Overview of your business cases." actions={<Link to="/create"><Button>Create business case</Button></Link>} />
      {list.isLoading ? <LoadingBlock text="Loading dashboard…" />
        : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} title="Could not load the dashboard" />
        : cases.length === 0 ? <EmptyState title="No business cases yet" description="Create a business case to get started." action={<Link to="/create"><Button>Create business case</Button></Link>} />
        : (
          <div className="space-y-6">
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat k="Total cases" v={`${cases.length}${more ? "+" : ""}`} />
              <Stat k="Drafts" v={count((c) => c.status === "draft")} />
              <Stat k="In review" v={count((c) => c.status === "in_review")} />
              <Stat k="Approved" v={count((c) => c.status === "approved")} />
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="By status">
                <ul className="space-y-1.5 text-sm">{CASE_STATUSES.map((s) => <li key={s} className="flex justify-between"><StatusBadge status={s} /><span className="font-medium">{count((c) => c.status === s)}</span></li>)}</ul>
              </Card>
              <Card title="By mode">
                <ul className="space-y-1.5 text-sm">{CASE_MODES.map((m) => <li key={m} className="flex justify-between"><span>{label(m)}</span><span className="font-medium">{count((c) => c.mode === m)}</span></li>)}</ul>
              </Card>
            </div>
            <Card title="Recently updated">
              <ul className="divide-y divide-slate-100">
                {recent.map((c) => (
                  <li key={c.id} className="flex items-center justify-between gap-3 py-2.5">
                    <Link to={`/cases/${c.id}`} className="min-w-0 truncate text-sm font-medium text-brand-700 hover:underline">{c.title}</Link>
                    <span className="flex shrink-0 items-center gap-3 text-xs text-slate-500"><StatusBadge status={c.status} /><span className="hidden sm:inline">{dateTime(c.updated_at)}</span></span>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        )}
    </div>
  );
}
const Stat = ({ k, v }: { k: string; v: React.ReactNode }) => (
  <div className="rounded-xl border border-slate-200 bg-white p-4"><p className="text-xs text-slate-500">{k}</p><p className="text-2xl font-semibold">{v}</p></div>
);
