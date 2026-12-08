// Display formatting only. Values are backend strings; nothing here computes a financial figure.
const LABELS: Record<string, string> = {
  one_time: "One-time", recurring: "Recurring", fixed: "Fixed", volume_x_unit: "Volume × unit cost", time_x_rate: "Time × rate",
  unit_saving: "Unit saving", fixed_monthly: "Fixed monthly", time_saving: "Productivity (time saving)", llm_usage: "LLM usage",
  in_review: "In review", ai_inferred: "AI inferred", user_provided: "User provided", document_supported: "Document supported",
  current_cost: "Current cost", cost_reduction: "Cost reduction", error_reduction: "Error reduction", revenue_uplift: "Revenue uplift",
  risk_avoidance: "Risk avoidance", data_preparation: "Data preparation", change_management: "Change management",
  support_maintenance: "Support & maintenance", cost_item: "Cost item", benefit_item: "Benefit item", case_input: "Input",
};
export function label(value: string | null | undefined): string {
  if (!value) return "—";
  if (LABELS[value]) return LABELS[value];
  const s = value.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Currency amount from a backend decimal string (Intl handles decimal strings without float rounding). */
export function money(value: string | null | undefined, currency: string): string {
  if (value === null || value === undefined || value === "") return "—";
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 2 }).format(value as unknown as number);
  } catch { return `${value} ${currency}`; }
}
export function number(value: string | null | undefined, maxFractionDigits = 4): string {
  if (value === null || value === undefined || value === "") return "—";
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: maxFractionDigits }).format(value as unknown as number);
}
/** A stored fraction ("0.700000") shown as a percentage by moving the decimal point in the string (no arithmetic). */
export function percent(fraction: string | null | undefined): string {
  if (fraction === null || fraction === undefined || fraction === "") return "—";
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(fraction);
  if (!m) return fraction;
  const [, sign, whole, frac = ""] = m;
  const padded = (frac + "00").slice(0, Math.max(2, frac.length));
  const intPart = (whole + padded.slice(0, 2)).replace(/^0+(?=\d)/, "");
  const rest = padded.slice(2).replace(/0+$/, "");
  return `${sign}${intPart}${rest ? "." + rest : ""}%`;
}
export function dateTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
