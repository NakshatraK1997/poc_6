import type { Assumption, BenefitItem, CaseInput, CostItem, SourceRef } from "./types";

// Form state is all strings (what inputs hold). Payload builders turn it into the JSON the backend validates.
// Decimals stay strings; no financial arithmetic happens here.

/** Move the decimal point in a decimal string by `places` (positive = right). String manipulation only. "5" -> "0.05" with -2. */
export function shiftDecimal(value: string, places: number): string {
  const m = /^(-?)(\d*)(?:\.(\d*))?$/.exec(value.trim());
  if (!m || (m[2] === "" && !m[3])) return value;
  const [, sign, whole, frac = ""] = m;
  let digits = whole + frac;
  let point = whole.length + places;
  if (point <= 0) { digits = "0".repeat(1 - point) + digits; point = 1; }
  if (point > digits.length) digits += "0".repeat(point - digits.length);
  let int = digits.slice(0, point).replace(/^0+(?=\d)/, "");
  const rest = digits.slice(point).replace(/0+$/, "");
  const out = `${int}${rest ? "." + rest : ""}`;
  return out === "0" ? "0" : `${sign}${out}`;
}
export const percentToFraction = (p: string) => shiftDecimal(p, -2);
export const fractionToPercent = (f: string) => shiftDecimal(f, 2);

const opt = (v: string) => (v.trim() === "" ? null : v.trim());
const int = (v: string) => (v.trim() === "" ? null : Number.parseInt(v, 10));
const intOr = (v: string, d: number) => (v.trim() === "" ? d : Number.parseInt(v, 10));

type Evidence = { evidence_type: string; docRef: string; extraRefs: SourceRef[] };
function sourceRefs(f: Evidence): SourceRef[] {
  return f.docRef.trim() ? [...f.extraRefs, { type: "document", label: f.docRef.trim() }] : f.extraRefs;
}
function splitRefs(refs: SourceRef[]) {
  const i = refs.findIndex((r) => r.type === "document" && r.label);
  return i < 0 ? { docRef: "", extraRefs: refs } : { docRef: refs[i].label ?? "", extraRefs: refs.filter((_, n) => n !== i) };
}

// ------------------------------------------------------------------ costs
export interface CostForm extends Evidence {
  name: string; cost_type: string; cost_method: string; category: string; amount: string; unit_cost: string; unit_label: string;
  driver: "input" | "direct"; volume_input_key: string; volume_per_month: string; quantity: string; volume_ramp_months: string;
  frequency: string; start_month: string; end_month: string; escalationPct: string; confidence: string; rationale: string;
}
export const emptyCostForm = (): CostForm => ({
  name: "", cost_type: "recurring", cost_method: "fixed", category: "licence", amount: "", unit_cost: "", unit_label: "", driver: "input",
  volume_input_key: "", volume_per_month: "", quantity: "", volume_ramp_months: "0", frequency: "monthly", start_month: "1", end_month: "",
  escalationPct: "0", confidence: "", evidence_type: "user_provided", rationale: "", docRef: "", extraRefs: [],
});
export function costFormFromItem(c: CostItem): CostForm {
  return {
    name: c.name, cost_type: c.cost_type, cost_method: c.cost_method, category: c.category, amount: c.amount ?? "", unit_cost: c.unit_cost ?? "",
    unit_label: c.unit_label ?? "", driver: c.volume_input_key ? "input" : "direct", volume_input_key: c.volume_input_key ?? "",
    volume_per_month: c.volume_per_month ?? "", quantity: c.quantity ?? "", volume_ramp_months: String(c.volume_ramp_months),
    frequency: c.frequency ?? "monthly", start_month: String(c.start_month), end_month: c.end_month === null ? "" : String(c.end_month),
    escalationPct: fractionToPercent(c.annual_escalation_rate), confidence: c.confidence ?? "", evidence_type: c.evidence_type ?? "",
    rationale: c.rationale ?? "", ...splitRefs(c.source_refs),
  };
}
/** Fields that do not apply to the chosen cost type/method are sent as null so a PATCH clears them (backend rules reject mixed fields). */
export function costPayload(f: CostForm): Record<string, unknown> {
  const recurring = f.cost_type === "recurring";
  const variable = f.cost_method === "volume_x_unit";
  return {
    name: f.name.trim(), cost_type: f.cost_type, cost_method: f.cost_method, category: f.category,
    amount: variable ? null : opt(f.amount),
    unit_cost: variable ? opt(f.unit_cost) : null,
    unit_label: variable ? opt(f.unit_label) : null,
    volume_input_key: variable && recurring && f.driver === "input" ? opt(f.volume_input_key) : null,
    volume_per_month: variable && recurring && f.driver === "direct" ? opt(f.volume_per_month) : null,
    quantity: variable && !recurring ? opt(f.quantity) : null,
    volume_ramp_months: variable && recurring ? intOr(f.volume_ramp_months, 0) : 0,
    frequency: recurring ? (variable ? "monthly" : f.frequency) : null,
    start_month: intOr(f.start_month, 0),
    end_month: recurring ? int(f.end_month) : null,
    annual_escalation_rate: recurring ? percentToFraction(f.escalationPct.trim() || "0") : "0",
    confidence: opt(f.confidence), evidence_type: opt(f.evidence_type), rationale: opt(f.rationale), source_refs: sourceRefs(f),
  };
}

// ------------------------------------------------------------------ benefits
export interface BenefitForm extends Evidence {
  name: string; benefit_type: string; calc_method: string; driver: "input" | "direct"; volume_input_key: string; volume_per_month: string;
  quantity_saved_per_unit: string; value_per_unit: string; fixed_monthly_amount: string; realisationPct: string; ramp_months: string;
  start_month: string; end_month: string; include_in_roi: boolean; confidence: string; rationale: string;
}
export const emptyBenefitForm = (): BenefitForm => ({
  name: "", benefit_type: "time_saving", calc_method: "time_x_rate", driver: "input", volume_input_key: "", volume_per_month: "",
  quantity_saved_per_unit: "", value_per_unit: "", fixed_monthly_amount: "", realisationPct: "100", ramp_months: "0", start_month: "1",
  end_month: "", include_in_roi: true, confidence: "", evidence_type: "user_provided", rationale: "", docRef: "", extraRefs: [],
});
export function benefitFormFromItem(b: BenefitItem): BenefitForm {
  return {
    name: b.name, benefit_type: b.benefit_type, calc_method: b.calc_method, driver: b.volume_input_key ? "input" : "direct",
    volume_input_key: b.volume_input_key ?? "", volume_per_month: b.volume_per_month ?? "", quantity_saved_per_unit: b.quantity_saved_per_unit ?? "",
    value_per_unit: b.value_per_unit ?? "", fixed_monthly_amount: b.fixed_monthly_amount ?? "", realisationPct: fractionToPercent(b.realisation_rate),
    ramp_months: String(b.ramp_months), start_month: String(b.start_month), end_month: b.end_month === null ? "" : String(b.end_month),
    include_in_roi: b.include_in_roi, confidence: b.confidence ?? "", evidence_type: b.evidence_type ?? "", rationale: b.rationale ?? "",
    ...splitRefs(b.source_refs),
  };
}
export function benefitPayload(f: BenefitForm): Record<string, unknown> {
  const fixed = f.calc_method === "fixed_monthly";
  return {
    name: f.name.trim(), benefit_type: f.benefit_type, calc_method: f.calc_method,
    volume_input_key: !fixed && f.driver === "input" ? opt(f.volume_input_key) : null,
    volume_per_month: !fixed && f.driver === "direct" ? opt(f.volume_per_month) : null,
    quantity_saved_per_unit: fixed ? null : opt(f.quantity_saved_per_unit),
    value_per_unit: fixed ? null : opt(f.value_per_unit),
    fixed_monthly_amount: fixed ? opt(f.fixed_monthly_amount) : null,
    realisation_rate: percentToFraction(f.realisationPct.trim() || "100"),
    ramp_months: intOr(f.ramp_months, 0), start_month: intOr(f.start_month, 1), end_month: int(f.end_month),
    include_in_roi: f.include_in_roi, confidence: opt(f.confidence), evidence_type: opt(f.evidence_type), rationale: opt(f.rationale),
    source_refs: sourceRefs(f),
  };
}

// ------------------------------------------------------------------ inputs
export interface InputForm { category: string; key: string; label: string; value_numeric: string; value_text: string; unit: string; notes: string }
export const emptyInputForm = (): InputForm => ({ category: "volume", key: "", label: "", value_numeric: "", value_text: "", unit: "", notes: "" });
export const inputFormFromItem = (i: CaseInput): InputForm => ({
  category: i.category, key: i.key, label: i.label, value_numeric: i.value_numeric ?? "", value_text: i.value_text ?? "", unit: i.unit ?? "", notes: i.notes ?? "",
});
export const inputPayload = (f: InputForm): Record<string, unknown> => ({
  category: f.category, key: f.key.trim(), label: f.label.trim(), value_numeric: opt(f.value_numeric), value_text: opt(f.value_text),
  unit: opt(f.unit), notes: opt(f.notes),
});

// ------------------------------------------------------------------ assumptions
export interface AssumptionForm { statement: string; category: string; impact_level: string; validated: boolean; linked_entity_type: string; linked_entity_id: string }
export const emptyAssumptionForm = (): AssumptionForm => ({ statement: "", category: "", impact_level: "", validated: false, linked_entity_type: "", linked_entity_id: "" });
export const assumptionFormFromItem = (a: Assumption): AssumptionForm => ({
  statement: a.statement, category: a.category ?? "", impact_level: a.impact_level ?? "", validated: a.validated,
  linked_entity_type: a.linked_entity_type ?? "", linked_entity_id: a.linked_entity_id ?? "",
});
export const assumptionPayload = (f: AssumptionForm): Record<string, unknown> => ({
  statement: f.statement.trim(), category: opt(f.category), impact_level: opt(f.impact_level), validated: f.validated,
  linked_entity_type: f.linked_entity_id ? opt(f.linked_entity_type) : null, linked_entity_id: f.linked_entity_type ? opt(f.linked_entity_id) : null,
});
