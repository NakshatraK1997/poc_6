import { useState } from "react";
import { Link } from "react-router-dom";
import { Pencil, Plus, Upload } from "lucide-react";
import clsx from "clsx";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingBlock, Modal, MutationError, PageHeader, SelectField, SuccessNote, Table, Td, TextArea, TextField, Th } from "../components/ui";
import { ApiError } from "../lib/api";
import { dateTime, label } from "../lib/format";
import { useLibraries, useReferenceList, useReferenceMutations } from "../lib/queries";
import { emptyReferenceForm, isCostLibrary, referenceFormFromRow, referencePayload, safeUrl, validateReference, type ReferenceForm } from "../lib/reference";
import { useSettings } from "../lib/settings";
import { BENEFIT_LIBRARIES, CONFIDENCES, COST_LIBRARIES, type LibraryInfo, type LibraryKey, type ReferenceRow } from "../lib/types";

const EMPTY_TEXT = "No data is shipped with the application. Add values only from a source you can cite.";

export function Libraries() {
  const { adminTools: admin } = useSettings();
  const libs = useLibraries();
  const [selected, setSelected] = useState<LibraryKey>("dev_rate_card");
  return (
    <div>
      <PageHeader title="Reference" subtitle={admin ? "Pricing and benchmark values the Cost and Benefit Modeller agents may cite. Every value needs a source." : "Pricing and benchmark values the AI agents may cite when they propose costs and benefits. Read-only."} />
      {libs.isLoading ? <LoadingBlock text="Loading libraries…" /> : libs.isError ? <ErrorState error={libs.error} onRetry={() => libs.refetch()} title="Could not load the libraries" />
        : (
          <div className="space-y-6">
            <p role="note" className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm text-slate-700">{libs.data!.notice}</p>
            <Picker infos={libs.data!.items} selected={selected} onSelect={setSelected} />
            <LibraryTable library={selected} admin={admin} />
          </div>
        )}
    </div>
  );
}

function Picker({ infos, selected, onSelect }: { infos: LibraryInfo[]; selected: LibraryKey; onSelect: (l: LibraryKey) => void }) {
  const info = (k: LibraryKey) => infos.find((i) => i.library === k);
  const group = (title: string, keys: readonly LibraryKey[]) => (
    <div>
      <h2 className="mb-2 text-sm font-semibold text-slate-900">{title}</h2>
      <div className="grid gap-2 sm:grid-cols-2">
        {keys.map((k) => (
          <button key={k} aria-pressed={selected === k} onClick={() => onSelect(k)}
            className={clsx("rounded-lg border px-3 py-2 text-left text-sm", selected === k ? "border-brand-500 bg-brand-50" : "border-slate-200 bg-white hover:bg-slate-50")}>
            <span className="block font-medium text-slate-900">{info(k)?.title ?? label(k)}</span>
            <span className="block text-xs text-slate-500">{info(k)?.active ?? 0} active · {info(k)?.verified ?? 0} verified</span>
          </button>
        ))}
      </div>
    </div>
  );
  return <div className="grid gap-6 lg:grid-cols-2">{group("Cost Modeller", COST_LIBRARIES)}{group("Benefit Modeller", BENEFIT_LIBRARIES)}</div>;
}

// ------------------------------------------------------------------ table
function LibraryTable({ library, admin }: { library: LibraryKey; admin: boolean }) {
  const { actor } = useSettings();
  const [active, setActive] = useState("active");
  const [verification, setVerification] = useState("");
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<ReferenceRow | "new" | null>(null);
  const [importing, setImporting] = useState(false);
  const [needActor, setNeedActor] = useState(false);
  const m = useReferenceMutations();
  const list = useReferenceList({ library, active: active === "all" ? undefined : active === "active", verification_status: verification || undefined, q: q || undefined });
  const rows = list.data?.items ?? [];
  const filtered = !!q || !!verification;
  const actorRequired = m.verify.error instanceof ApiError && m.verify.error.code === "actor.required";
  const verify = (r: ReferenceRow, verified: boolean) => {
    if (verified && !actor.trim()) { setNeedActor(true); return; } // the server would answer 422 actor.required
    setNeedActor(false);
    m.verify.mutate({ id: r.id, verified });
  };
  const actorMessage = (needActor || actorRequired) && (
    <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
      Verifying records who checked the source, so your name is needed. Enter it under <Link to="/settings" className="font-medium underline">Settings</Link> as “Actor name (not verified)”, then try again. The name is not authenticated.
    </p>
  );
  return (
    <Card title={`${label(library)} values`} actions={admin ? <><Button variant="secondary" onClick={() => setImporting(true)}><Upload className="h-4 w-4" />Import JSON</Button><Button onClick={() => setEditing("new")}><Plus className="h-4 w-4" />Add value</Button></> : undefined}>
      <form className="mb-4 flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); setQ(qInput.trim()); }}>
        <div className="w-44"><SelectField label="Show" options={[{ value: "active", label: "Active" }, { value: "retired", label: "Retired" }, { value: "all", label: "All" }]} value={active} onChange={(e) => setActive(e.target.value)} /></div>
        <div className="w-44"><SelectField label="Verification" placeholder="Any" options={[{ value: "unverified", label: "Unverified" }, { value: "verified", label: "Verified" }]} value={verification} onChange={(e) => setVerification(e.target.value)} /></div>
        <div className="w-56"><TextField label="Search" value={qInput} onChange={(e) => setQInput(e.target.value)} maxLength={100} /></div>
        <Button type="submit" variant="secondary">Search</Button>
      </form>
      <div className="mb-3 space-y-2">
        {actorMessage}
        {!actorRequired && <MutationError error={m.verify.error} />}
        <MutationError error={m.update.error} />
      </div>
      {list.isLoading ? <LoadingBlock text="Loading values…" /> : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} title="Could not load the values" />
        : rows.length === 0 ? (filtered || active !== "active"
          ? <EmptyState title="No values match" description="Change the filters to see more." />
          : <EmptyState title="This library is empty" description={admin ? EMPTY_TEXT : "No values have been added yet. The AI agents will not cite any for this library."} action={admin ? <Button onClick={() => setEditing("new")}>Add value</Button> : undefined} />)
        : (
          <>
            <Table caption={`${label(library)} values`}>
              <thead><tr><Th>Name</Th><Th>Industry / region</Th><Th>Unit</Th><Th>Currency</Th><Th>Low / expected / high</Th><Th>Source</Th><Th>Confidence</Th><Th>Assumptions</Th><Th>Verification</Th><Th>Active</Th>{admin && <Th />}</tr></thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((r) => (
                  <tr key={r.id} data-testid="reference-row">
                    <Td className="font-medium">{r.name}{r.attributes?.token_direction ? <span className="block text-xs font-normal text-slate-500">{String(r.attributes.token_direction)} tokens{r.attributes.provider ? ` · ${String(r.attributes.provider)}` : ""}{r.attributes.model ? ` · ${String(r.attributes.model)}` : ""}</span> : null}</Td>
                    <Td>{[r.industry, r.region].filter(Boolean).join(" / ") || "—"}</Td><Td>{r.unit}</Td><Td>{r.currency ?? "—"}</Td>
                    <Td className="whitespace-nowrap font-mono text-xs">{r.value_low} / {r.value_expected} / {r.value_high}</Td>
                    <Td><p>{r.source_name}</p>{r.source_reference && <p className="text-xs text-slate-500">{r.source_reference}</p>}
                      {r.source_date && <p className="text-xs text-slate-500">{r.source_date}</p>}
                      {safeUrl(r.source_url) && <a href={safeUrl(r.source_url)!} target="_blank" rel="noreferrer noopener" className="text-xs text-brand-700 underline">Source link</a>}</Td>
                    <Td>{label(r.confidence)}</Td><Td className="max-w-xs whitespace-pre-wrap text-xs">{r.assumptions}</Td>
                    <Td>{r.verification_status === "verified"
                      ? <><Badge tone="green">Verified</Badge><span className="mt-1 block text-xs text-slate-500">by {r.verified_by ?? "unknown"} (name is not authenticated){r.verified_at ? `, ${dateTime(r.verified_at)}` : ""}</span></>
                      : <Badge>Unverified</Badge>}</Td>
                    <Td>{r.active ? <Badge tone="green">Active</Badge> : <Badge tone="slate">Retired</Badge>}</Td>
                    {admin && <Td>
                      <div className="flex flex-wrap justify-end gap-1">
                        <Button variant="ghost" aria-label={`Edit ${r.name}`} onClick={() => setEditing(r)}><Pencil className="h-4 w-4" /></Button>
                        <Button variant="ghost" aria-label={`${r.verification_status === "verified" ? "Unverify" : "Verify"} ${r.name}`} loading={m.verify.isPending && m.verify.variables?.id === r.id} onClick={() => verify(r, r.verification_status !== "verified")}>{r.verification_status === "verified" ? "Unverify" : "Verify"}</Button>
                        <Button variant="ghost" aria-label={`${r.active ? "Retire" : "Reactivate"} ${r.name}`} loading={m.update.isPending && m.update.variables?.id === r.id} onClick={() => m.update.mutate({ id: r.id, body: { active: !r.active } })}>{r.active ? "Retire" : "Reactivate"}</Button>
                      </div>
                    </Td>}
                  </tr>
                ))}
              </tbody>
            </Table>
            <p className="mt-2 text-xs text-slate-500">Showing {rows.length} of {list.data!.total}. “Verified” means a person checked the source, not that anyone approved the value.</p>
          </>
        )}
      {editing && <ReferenceModal library={library} row={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {importing && <ImportModal onClose={() => setImporting(false)} />}
    </Card>
  );
}

// ------------------------------------------------------------------ create / edit
function ReferenceModal({ library, row, onClose }: { library: LibraryKey; row: ReferenceRow | null; onClose: () => void }) {
  const m = useReferenceMutations();
  const mut = row ? m.update : m.create;
  const [f, setF] = useState<ReferenceForm>(row ? referenceFormFromRow(row) : emptyReferenceForm());
  const [errors, setErrors] = useState<Record<string, string>>({});
  const set = (k: keyof ReferenceForm) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const server = mut.error instanceof ApiError ? mut.error : null;
  const err = (k: string) => errors[k] ?? server?.fieldError(k);
  const cost = isCostLibrary(library);
  const submit = () => {
    const found = validateReference(f, library);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const body = referencePayload(f, library, row?.attributes);
    if (row) m.update.mutate({ id: row.id, body }, { onSuccess: onClose });
    else m.create.mutate({ library, ...body }, { onSuccess: onClose });
  };
  return (
    <Modal title={row ? `Edit ${row.name}` : `Add a ${label(library).toLowerCase()} value`} onClose={onClose} wide>
      <form className="space-y-4" noValidate onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Name" required value={f.name} onChange={set("name")} error={err("name")} />
          <TextField label="Unit" required value={f.unit} onChange={set("unit")} placeholder="e.g. per day" error={err("unit")} />
          <TextField label="Currency" required={cost} maxLength={3} value={f.currency} onChange={set("currency")} hint={cost ? "3-letter code, required for cost libraries" : "Optional"} error={err("currency")} />
          <SelectField label="Confidence" required placeholder="Select confidence" options={CONFIDENCES} value={f.confidence} onChange={set("confidence")} error={err("confidence")} />
          <TextField label="Low value" required inputMode="decimal" value={f.value_low} onChange={set("value_low")} error={err("value_low")} />
          <TextField label="Expected value" required inputMode="decimal" value={f.value_expected} onChange={set("value_expected")} error={err("value_expected")} />
          <TextField label="High value" required inputMode="decimal" value={f.value_high} onChange={set("value_high")} error={err("value_high")} />
          <TextField label="Source name" required value={f.source_name} onChange={set("source_name")} error={err("source_name")} />
          <TextField label="Source reference" value={f.source_reference} onChange={set("source_reference")} hint="Document, page, section or table" error={err("source_reference")} />
          <TextField label="Source link" type="url" value={f.source_url} onChange={set("source_url")} placeholder="https://" error={err("source_url")} />
          <TextField label="Source date" type="date" value={f.source_date} onChange={set("source_date")} error={err("source_date")} />
          <TextField label="Industry" value={f.industry} onChange={set("industry")} error={err("industry")} />
          <TextField label="Region" value={f.region} onChange={set("region")} error={err("region")} />
          {library === "llm_pricing" && <SelectField label="Token direction" required placeholder="Select direction" options={["input", "output"]} value={f.token_direction} onChange={set("token_direction")} error={err("token_direction") ?? err("attributes")} />}
          {library === "llm_pricing" && <TextField label="Provider" value={f.provider} onChange={set("provider")} />}
          {library === "llm_pricing" && <TextField label="Model" value={f.model} onChange={set("model")} />}
        </div>
        <TextArea label="Assumptions" required value={f.assumptions} onChange={set("assumptions")} hint="Conditions under which the value holds" error={err("assumptions")} />
        <MutationError error={mut.error} />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" loading={mut.isPending}>Save</Button></div>
      </form>
    </Modal>
  );
}

// ------------------------------------------------------------------ bulk import
function ImportModal({ onClose }: { onClose: () => void }) {
  const m = useReferenceMutations();
  const [text, setText] = useState("");
  const [parseError, setParseError] = useState<string | null>(null);
  const submit = () => {
    let parsed: unknown;
    try { parsed = JSON.parse(text); } catch { setParseError("That is not valid JSON."); return; }
    const items = (parsed as { items?: unknown })?.items;
    if (!Array.isArray(items) || items.length === 0) { setParseError('Expected JSON like {"items": [ ... ]} with at least one row.'); return; }
    setParseError(null);
    m.importRows.mutate(items);
  };
  return (
    <Modal title="Import values from JSON" onClose={onClose} wide>
      <div className="space-y-4">
        <p className="text-sm text-slate-600">Paste <code>{'{"items": [ ... ]}'}</code>. Each row needs a library, source, assumptions, confidence and a low/expected/high range. The import is all-or-nothing: if one row is invalid, nothing is saved.</p>
        <TextArea label="JSON" rows={10} value={text} onChange={(e) => { setText(e.target.value); setParseError(null); }} error={parseError ?? undefined} />
        <MutationError error={m.importRows.error} />
        {m.importRows.isSuccess && <SuccessNote>{m.importRows.data.created} value(s) imported.</SuccessNote>}
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Close</Button><Button loading={m.importRows.isPending} disabled={!text.trim()} onClick={submit}>Import</Button></div>
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ LLM token cost calculator
