import { Link } from "react-router-dom";
import clsx from "clsx";
import { Check } from "lucide-react";
import type { StageInfo, StageKey } from "../lib/stages";

/** Horizontal five-stage indicator shown while a business case is open. Later stages unlock as earlier ones are completed. */
export function StageStepper({ caseId, stages, active, reach }: { caseId: string; stages: StageInfo[]; active: StageKey; reach: number }) {
  return (
    <nav aria-label="Business case stages" className="mb-6">
      <ol className="grid gap-2 sm:grid-cols-5">
        {stages.map((s, i) => {
          const open = i < reach;
          const isActive = s.key === active;
          const inner = (
            <>
              <span className={clsx("flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                s.status === "done" ? "bg-emerald-600 text-white" : isActive || s.status === "current" ? "bg-brand-600 text-white" : "bg-slate-200 text-slate-500")}>
                {s.status === "done" ? <Check className="h-3.5 w-3.5" aria-hidden /> : i + 1}
              </span>
              <span className="min-w-0"><span className="block truncate text-sm font-medium text-slate-900">{s.label}</span><span className="block truncate text-xs text-slate-500">{s.detail}</span></span>
            </>
          );
          const cls = clsx("flex items-center gap-2.5 rounded-lg border px-3 py-2.5", isActive ? "border-brand-500 bg-brand-50/60" : "border-slate-200 bg-white", open ? "hover:bg-slate-50" : "opacity-60");
          return (
            <li key={s.key} data-status={s.status}>
              {open ? <Link to={`/cases/${caseId}/${s.key}`} aria-current={isActive ? "step" : undefined} className={cls}>{inner}</Link>
                : <span aria-disabled="true" title="Finish the earlier stage first" className={cls}>{inner}</span>}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
