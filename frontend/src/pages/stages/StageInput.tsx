import { useRef, useState } from "react";
import clsx from "clsx";
import { ArrowRight, DownloadCloud, FileText, PenLine, Upload } from "lucide-react";
import { Badge, Button, Card, MutationError, SuccessNote, TextArea, TextField } from "../../components/ui";
import { ImportBody } from "../Poc4Import";
import { useInputs, usePatchCase, useUploadDocument } from "../../lib/queries";
import { documentsOf } from "../../lib/stages";
import type { CaseDetail } from "../../lib/types";

type Method = "upload" | "manual" | "poc4";
const METHODS: { key: Method; title: string; text: string; icon: typeof Upload }[] = [
  { key: "upload", title: "Upload a document", text: "PDF, DOCX or TXT describing the use case", icon: Upload },
  { key: "manual", title: "Enter a use case", text: "Describe it yourself", icon: PenLine },
  { key: "poc4", title: "Import from POC 4", text: "Reuse a process analysis", icon: DownloadCloud },
];
const MAX_MB = 10;

/** Stage 1. Document upload is the primary path; manual entry and the POC 4 import feed the same case. */
export function StageInput({ c, readOnly, onNext }: { c: CaseDetail; readOnly: boolean; onNext: () => void }) {
  const [method, setMethod] = useState<Method>("upload");
  return (
    <div className="space-y-6">
      <div role="tablist" aria-label="How do you want to start?" className="grid gap-3 sm:grid-cols-3">
        {METHODS.map(({ key, title, text, icon: Icon }) => (
          <button key={key} role="tab" aria-selected={method === key} onClick={() => setMethod(key)}
            className={clsx("flex items-start gap-3 rounded-xl border p-4 text-left transition", method === key ? "border-brand-500 bg-brand-50/60 ring-1 ring-brand-500" : "border-slate-200 bg-white hover:bg-slate-50")}>
            <Icon className="mt-0.5 h-5 w-5 shrink-0 text-brand-600" aria-hidden />
            <span><span className="block text-sm font-semibold text-slate-900">{title}{key === "upload" && <span className="ml-2 align-middle"><Badge tone="indigo">Recommended</Badge></span>}</span><span className="block text-xs text-slate-500">{text}</span></span>
          </button>
        ))}
      </div>
      {method === "upload" && <UploadPanel c={c} readOnly={readOnly} onNext={onNext} />}
      {method === "manual" && <ManualPanel c={c} readOnly={readOnly} onNext={onNext} />}
      {method === "poc4" && (
        <div className="space-y-4">
          <ImportBody caseId={c.id} readOnly={readOnly} />
          <div className="flex justify-end"><Button onClick={onNext}>Continue<ArrowRight className="h-4 w-4" /></Button></div>
        </div>
      )}
    </div>
  );
}

function UploadPanel({ c, readOnly, onNext }: { c: CaseDetail; readOnly: boolean; onNext: () => void }) {
  const inputs = useInputs(c.id);
  const upload = useUploadDocument(c.id);
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const ref = useRef<HTMLInputElement>(null);
  const docs = documentsOf(inputs.data ?? []);
  const pick = (f: File | null) => {
    setFile(null); setProblem(null); upload.reset();
    if (!f) return;
    if (!/\.(pdf|docx|txt)$/i.test(f.name)) return setProblem("Choose a PDF, DOCX or TXT file.");
    if (f.size > MAX_MB * 1024 * 1024) return setProblem(`The file is larger than ${MAX_MB} MB.`);
    setFile(f);
  };
  const result = upload.data;
  return (
    <div className="space-y-4">
      <Card title="Upload a document">
        <p className="text-sm text-slate-600">Upload a document that describes the AI use case. We read it and pull out the problem, the current process and the proposed solution for you to check.</p>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <input ref={ref} id="document-file" type="file" accept=".pdf,.docx,.txt" aria-label="Document file" disabled={readOnly} onChange={(e) => pick(e.target.files?.[0] ?? null)}
            className="block w-full max-w-md text-sm text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3.5 file:py-2 file:text-sm file:font-medium file:text-slate-700 hover:file:bg-slate-200" />
          <Button loading={upload.isPending} disabled={!file || readOnly} onClick={() => file && upload.mutate(file, { onSuccess: () => { setFile(null); if (ref.current) ref.current.value = ""; } })}><Upload className="h-4 w-4" />Upload and extract</Button>
        </div>
        <p className="mt-2 text-xs text-slate-500">PDF, DOCX or TXT, up to {MAX_MB} MB. Scanned images need OCR first.</p>
        {problem && <p role="alert" className="mt-2 text-sm text-red-600">{problem}</p>}
        {upload.isPending && <p role="status" className="mt-3 text-sm text-slate-600">Reading the document and extracting the details… this can take a moment.</p>}
        <div className="mt-3"><MutationError error={upload.error} onReload={() => upload.reset()} /></div>
        {result && result.document.status === "extracted" && (
          <div className="mt-3"><SuccessNote>Extracted {result.extracted.length} of 6 details from {result.document.filename}.{result.missing.length > 0 && ` ${result.missing.length} could not be found; you will be asked for them next.`}</SuccessNote></div>
        )}
        {result && result.document.status === "failed" && (
          <p role="status" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">The document was saved but its details could not be extracted automatically. You can type them in on the next step.</p>
        )}
      </Card>
      <Card title="Uploaded documents">
        {docs.length === 0 ? <p className="text-sm text-slate-500">No document uploaded yet.</p> : (
          <ul className="divide-y divide-slate-100">
            {docs.map((d) => {
              const failed = (d.notes ?? "").startsWith("failed");
              return (
                <li key={d.id} data-testid="document-row" className="flex flex-wrap items-start justify-between gap-2 py-2.5">
                  <div className="flex min-w-0 items-start gap-2"><FileText className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" aria-hidden />
                    <div className="min-w-0"><p className="truncate text-sm font-medium text-slate-900">{d.value_text}</p><p className="text-xs text-slate-500">{(d.notes ?? "").replace(/^(extracted|failed): /, "")}</p></div></div>
                  <Badge tone={failed ? "amber" : "green"}>{failed ? "Extraction failed" : "Extracted"}</Badge>
                </li>
              );
            })}
          </ul>
        )}
        <p className="mt-3 text-xs text-slate-500">Documents are evidence, not verified data. Nothing in them is used until you confirm it.</p>
      </Card>
      <div className="flex justify-end"><Button onClick={onNext} disabled={docs.length === 0}>Continue to review<ArrowRight className="h-4 w-4" /></Button></div>
    </div>
  );
}

function ManualPanel({ c, readOnly, onNext }: { c: CaseDetail; readOnly: boolean; onNext: () => void }) {
  const patch = usePatchCase(c.id);
  const [title, setTitle] = useState(c.use_case_title ?? "");
  const [description, setDescription] = useState(c.use_case_description ?? "");
  const [company, setCompany] = useState(c.company_name ?? "");
  const [saved, setSaved] = useState(false);
  const ok = title.trim() !== "" && description.trim().length >= 10;
  return (
    <Card title="Describe the use case">
      <form className="space-y-4" onSubmit={(e) => {
        e.preventDefault();
        patch.mutate({ use_case_title: title.trim(), use_case_description: description.trim(), ...(company.trim() ? { company_name: company.trim() } : {}) }, { onSuccess: () => setSaved(true) });
      }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Use case name" required value={title} onChange={(e) => { setTitle(e.target.value); setSaved(false); }} maxLength={200} />
          <TextField label="Company" value={company} onChange={(e) => { setCompany(e.target.value); setSaved(false); }} maxLength={200} />
        </div>
        <TextArea label="What do you want to achieve with AI?" required rows={6} value={description} onChange={(e) => { setDescription(e.target.value); setSaved(false); }} maxLength={4000}
          hint="A few sentences are enough. You will be asked for anything that is missing." />
        <MutationError error={patch.error} onReload={() => patch.reset()} />
        {saved && <SuccessNote>Saved.</SuccessNote>}
        <div className="flex justify-end gap-2">
          <Button type="submit" variant="secondary" loading={patch.isPending} disabled={!ok || readOnly}>Save</Button>
          <Button disabled={!saved && !(c.use_case_description && c.use_case_title)} onClick={onNext}>Continue to review<ArrowRight className="h-4 w-4" /></Button>
        </div>
      </form>
    </Card>
  );
}

