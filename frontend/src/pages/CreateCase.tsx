import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { Button, Card, MutationError, PageHeader, TextField } from "../components/ui";
import { useCreateCase } from "../lib/queries";
import { ApiError } from "../lib/api";

/** Starts a business case with just a name; the document, manual entry or POC 4 import follows in stage 1. */
export function CreateCase() {
  const nav = useNavigate();
  const create = useCreateCase();
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const err = create.error instanceof ApiError ? create.error : null;
  return (
    <div className="mx-auto max-w-2xl">
      <PageHeader title="Create business case" subtitle="Give it a name. Next you will upload a document, describe the use case or import it from POC 4." />
      <Card>
        <form className="space-y-4" onSubmit={(e) => {
          e.preventDefault();
          create.mutate({ title: title.trim(), mode: "independent", ...(company.trim() ? { company_name: company.trim() } : {}) }, { onSuccess: (c) => nav(`/cases/${c.id}/input`) });
        }}>
          <TextField label="Business case name" required autoFocus value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} placeholder="e.g. Invoice triage automation" error={err?.fieldError("title")} />
          <TextField label="Company (optional)" value={company} onChange={(e) => setCompany(e.target.value)} maxLength={200} error={err?.fieldError("company_name")} />
          <MutationError error={create.error} onReload={() => create.reset()} />
          <div className="flex justify-end"><Button type="submit" loading={create.isPending} disabled={!title.trim()}>Create and continue<ArrowRight className="h-4 w-4" /></Button></div>
        </form>
      </Card>
    </div>
  );
}
