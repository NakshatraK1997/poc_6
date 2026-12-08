import { useState } from "react";
import { Eye, EyeOff, ShieldCheck } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { clearApiKey, saveSettings, setAdminTools, useSettings } from "../lib/settings";
import { Button, Card, CheckboxField, ErrorState, PageHeader, SuccessNote, TextField } from "../components/ui";

type Check = { state: "idle" } | { state: "running" } | { state: "ok"; message: string } | { state: "error"; error: unknown };

export function SettingsPage() {
  const s = useSettings();
  const qc = useQueryClient();
  const [baseUrl, setBaseUrl] = useState(s.baseUrl);
  const [apiKey, setApiKey] = useState(s.apiKey);
  const [actor, setActor] = useState(s.actor);
  const [show, setShow] = useState(false);
  const [saved, setSaved] = useState(false);
  const [check, setCheck] = useState<Check>({ state: "idle" });

  const save = () => {
    saveSettings({ baseUrl, apiKey, actor });
    qc.clear();
    setSaved(true);
    setCheck({ state: "idle" });
  };
  const test = async () => {
    saveSettings({ baseUrl, apiKey, actor });
    setCheck({ state: "running" });
    try {
      await api.health();
      await api.get("/business-cases", { limit: 1 }); // authenticated call proves the key is accepted
      setCheck({ state: "ok", message: "Backend reachable and API key accepted." });
    } catch (e) {
      setCheck({ state: "error", error: e });
    }
  };
  const clearKey = () => { clearApiKey(); setApiKey(""); qc.clear(); setSaved(false); };

  return (
    <div className="max-w-2xl">
      <PageHeader title="Settings" subtitle="Connection to the POC 6 backend API." />
      <Card title="API configuration">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save(); }}>
          <TextField label="API base URL" value={baseUrl} onChange={(e) => { setBaseUrl(e.target.value); setSaved(false); }}
            placeholder="Leave empty to use the same origin" hint="Requests go to <base URL>/api/…. Leave empty when the dev proxy or a reverse proxy serves the API." />
          <div>
            <TextField label="API key" type={show ? "text" : "password"} autoComplete="off" value={apiKey}
              onChange={(e) => { setApiKey(e.target.value); setSaved(false); }} hint="Sent only in the X-API-Key header. Kept in this tab's session storage and cleared when the tab closes." />
            <div className="mt-2 flex gap-2">
              <Button variant="ghost" onClick={() => setShow(!show)} aria-label={show ? "Hide API key" : "Show API key"}>
                {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}{show ? "Hide" : "Show"}
              </Button>
              <Button variant="ghost" onClick={clearKey} disabled={!apiKey && !s.apiKey}>Clear key</Button>
            </div>
          </div>
          <TextField label="Actor name (not verified)" value={actor} onChange={(e) => { setActor(e.target.value); setSaved(false); }}
            hint="Sent as X-Actor with changes and recorded in the audit trail. It is free text and not verified in this phase; it is required to mark a library value as verified." />
          <div className="flex flex-wrap gap-2">
            <button type="submit" className="rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-brand-700">Save settings</button>
            <Button variant="secondary" onClick={test} loading={check.state === "running"}>Test connection</Button>
          </div>
        </form>
        <div className="mt-4 space-y-3" aria-live="polite">
          {saved && <SuccessNote>Settings saved.</SuccessNote>}
          {check.state === "ok" && <SuccessNote>{check.message}</SuccessNote>}
          {check.state === "error" && (
            <ErrorState title="Connection failed" error={check.error} />
          )}
        </div>
      </Card>
      <div className="mt-4">
        <Card title="Administrator">
          <CheckboxField label="Show reference-data editing tools" checked={s.adminTools} onChange={(e) => setAdminTools(e.target.checked)}
            hint="For administrators only. Shows the controls to add, edit, verify and import the pricing and benchmark values that the AI agents may cite. Not needed to build a business case." />
        </Card>
      </div>
      <div className="mt-4 flex gap-3 rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-600">
        <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" aria-hidden />
        <p>This app only ever holds the shared API key you enter here. Backend secrets (database URL, Supabase service-role key) stay on the server and are never requested by or bundled into the frontend. Do not put the API key in a <code>VITE_*</code> variable: those are compiled into the public bundle.</p>
      </div>
    </div>
  );
}
