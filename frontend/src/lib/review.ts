import { ApiError } from "./api";
import type { SourceRef } from "./types";

/** Maps the backend's `decisions[i].field` issue paths back to the row ids that were sent, so each row can show its own error. */
export function rowErrors(error: unknown, decisions: { id: string }[] | undefined): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  if (!(error instanceof ApiError) || !decisions) return out;
  for (const issue of error.issues) {
    const m = /^decisions\[(\d+)\]/.exec(issue.path ?? "");
    const id = m ? decisions[Number(m[1])]?.id : undefined;
    if (id) (out[id] ??= []).push(issue.message);
  }
  return out;
}

/** Human text for one evidence entry. Library references ("reference") are shown as such with their label or id. */
export function sourceRefText(r: SourceRef): string {
  const what = r.label ?? r.quote ?? r.path ?? r.id ?? "";
  if (r.type === "reference") return `Library reference: ${what}`;
  return `${r.type.replace(/_/g, " ")}${what ? `: ${what}` : ""}`;
}
