import { COST_LIBRARIES, type LibraryKey, type ReferenceRow } from "./types";

// Form state is all strings. Values stay decimal strings: they are compared and sent as text, never converted for arithmetic.
export interface ReferenceForm {
  name: string; unit: string; currency: string; value_low: string; value_expected: string; value_high: string;
  source_name: string; source_reference: string; source_url: string; source_date: string; assumptions: string; confidence: string;
  industry: string; region: string; token_direction: string; provider: string; model: string;
}
export const isCostLibrary = (l: string) => (COST_LIBRARIES as readonly string[]).includes(l);

export const emptyReferenceForm = (): ReferenceForm => ({
  name: "", unit: "", currency: "", value_low: "", value_expected: "", value_high: "", source_name: "", source_reference: "", source_url: "", source_date: "",
  assumptions: "", confidence: "", industry: "", region: "", token_direction: "", provider: "", model: "",
});
export const referenceFormFromRow = (r: ReferenceRow): ReferenceForm => ({
  name: r.name, unit: r.unit, currency: r.currency ?? "", value_low: r.value_low, value_expected: r.value_expected, value_high: r.value_high,
  source_name: r.source_name, source_reference: r.source_reference ?? "", source_url: r.source_url ?? "", source_date: r.source_date ?? "", assumptions: r.assumptions,
  confidence: r.confidence, industry: r.industry ?? "", region: r.region ?? "", token_direction: String(r.attributes?.token_direction ?? ""),
  provider: String(r.attributes?.provider ?? ""), model: String(r.attributes?.model ?? ""),
});

/** Compares two non-negative decimal strings without converting them to numbers. NaN when either is not a plain decimal. */
export function compareDecimal(a: string, b: string): number {
  const re = /^(\d+)(?:\.(\d+))?$/;
  const x = re.exec(a.trim()), y = re.exec(b.trim());
  if (!x || !y) return NaN;
  const wx = x[1].replace(/^0+(?=\d)/, ""), wy = y[1].replace(/^0+(?=\d)/, "");
  if (wx.length !== wy.length) return wx.length < wy.length ? -1 : 1;
  if (wx !== wy) return wx < wy ? -1 : 1;
  const fl = Math.max((x[2] ?? "").length, (y[2] ?? "").length);
  const fx = (x[2] ?? "").padEnd(fl, "0"), fy = (y[2] ?? "").padEnd(fl, "0");
  return fx === fy ? 0 : fx < fy ? -1 : 1;
}
export const isDecimal = (v: string) => /^\d+(\.\d+)?$/.test(v.trim());

export function validateReference(f: ReferenceForm, library: LibraryKey): Record<string, string> {
  const e: Record<string, string> = {};
  if (!f.name.trim()) e.name = "Name is required.";
  if (!f.unit.trim()) e.unit = "Unit is required.";
  if (isCostLibrary(library) && !/^[A-Za-z]{3}$/.test(f.currency.trim())) e.currency = "A 3-letter currency code is required for cost libraries.";
  for (const k of ["value_low", "value_expected", "value_high"] as const) if (!isDecimal(f[k])) e[k] = "Enter a number of 0 or more.";
  if (!e.value_low && !e.value_expected && compareDecimal(f.value_low, f.value_expected) > 0) e.value_low = "Low must not be greater than expected.";
  if (!e.value_expected && !e.value_high && compareDecimal(f.value_expected, f.value_high) > 0) e.value_expected = "Expected must not be greater than high.";
  if (!f.source_name.trim()) e.source_name = "A source name is required: add values only from a source you can cite.";
  if (!f.assumptions.trim()) e.assumptions = "Assumptions are required.";
  if (!f.confidence) e.confidence = "Confidence is required.";
  if (f.source_url.trim() && !/^https?:\/\//i.test(f.source_url.trim())) e.source_url = "The link must start with http:// or https://.";
  if (library === "llm_pricing" && !["input", "output"].includes(f.token_direction)) e.token_direction = "Choose input or output tokens.";
  return e;
}

const opt = (v: string) => (v.trim() ? v.trim() : null);
export function referencePayload(f: ReferenceForm, library: LibraryKey, existingAttributes: ReferenceRow["attributes"] = {}): Record<string, unknown> {
  const attributes: Record<string, unknown> = { ...existingAttributes };
  if (library === "llm_pricing") {
    attributes.token_direction = f.token_direction;
    for (const k of ["provider", "model"] as const) { if (f[k].trim()) attributes[k] = f[k].trim(); else delete attributes[k]; }
  }
  return {
    name: f.name.trim(), unit: f.unit.trim(), currency: isCostLibrary(library) ? f.currency.trim().toUpperCase() : opt(f.currency)?.toUpperCase() ?? null,
    value_low: f.value_low.trim(), value_expected: f.value_expected.trim(), value_high: f.value_high.trim(),
    source_name: f.source_name.trim(), source_reference: opt(f.source_reference), source_url: opt(f.source_url), source_date: opt(f.source_date),
    assumptions: f.assumptions.trim(), confidence: f.confidence, industry: opt(f.industry), region: opt(f.region), attributes,
  };
}
/** Only http(s) links are rendered as links (a stored value could otherwise be a javascript: URL). */
export const safeUrl = (u: string | null) => (u && /^https?:\/\//i.test(u) ? u : null);
