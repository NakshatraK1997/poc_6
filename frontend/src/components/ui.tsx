import { useEffect, useId, useRef, type ReactNode, type SelectHTMLAttributes, type InputHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { AlertCircle, CheckCircle2, Clock, Inbox, Loader2, X } from "lucide-react";
import { ApiError } from "../lib/api";
import { label } from "../lib/format";

// ------------------------------------------------------------------ buttons, cards, badges
type Variant = "primary" | "secondary" | "danger" | "ghost";
const variants: Record<Variant, string> = {
  primary: "bg-brand-600 text-white hover:bg-brand-700 disabled:bg-brand-600/50",
  secondary: "bg-white text-slate-700 ring-1 ring-slate-300 hover:bg-slate-50 disabled:text-slate-400",
  danger: "bg-red-600 text-white hover:bg-red-700 disabled:bg-red-600/50",
  ghost: "text-slate-600 hover:bg-slate-100 disabled:text-slate-400",
};
export function Button({ variant = "primary", loading, className, children, disabled, ...rest }:
  { variant?: Variant; loading?: boolean } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" {...rest} disabled={disabled || loading}
      className={clsx("inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 disabled:cursor-not-allowed", variants[variant], className)}>
      {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={clsx("rounded-xl border border-slate-200 bg-white shadow-sm", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
          <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">{actions}</div>
    </div>
  );
}

const tones = {
  slate: "bg-slate-100 text-slate-700", green: "bg-emerald-50 text-emerald-700", amber: "bg-amber-50 text-amber-700",
  red: "bg-red-50 text-red-700", blue: "bg-sky-50 text-sky-700", indigo: "bg-brand-50 text-brand-700",
};
export function Badge({ tone = "slate", children }: { tone?: keyof typeof tones; children: ReactNode }) {
  return <span className={clsx("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium", tones[tone])}>{children}</span>;
}
const statusTone: Record<string, keyof typeof tones> = {
  draft: "slate", scoped: "blue", modelled: "blue", analysed: "indigo", in_review: "amber", approved: "green", rejected: "red", archived: "slate",
  accepted: "green", proposed: "amber",
  succeeded: "green", failed: "red", running: "blue", queued: "slate", awaiting_review: "amber", cancelled: "slate",
  done: "green", current: "blue", pending: "slate", blocked: "red",
};
export const StatusBadge = ({ status }: { status: string }) => <Badge tone={statusTone[status] ?? "slate"}>{label(status)}</Badge>;

// ------------------------------------------------------------------ states
export function LoadingBlock({ text = "Loading…" }: { text?: string }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
      <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> {text}
    </div>
  );
}

export function ErrorState({ error, onRetry, title = "Something went wrong" }: { error: unknown; onRetry?: () => void; title?: string }) {
  const e = error instanceof ApiError ? error : null;
  const message = e?.message ?? (error instanceof Error ? error.message : "Unexpected error");
  const needsSettings = !!e && (e.isUnauthorized || e.code === "client.no_api_key" || e.code === "client.network");
  return (
    <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-5">
      <div className="flex items-start gap-3">
        <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-red-800">{e?.isUnauthorized ? "Not authorised" : title}</p>
          <p className="mt-1 text-sm text-red-700">{message}</p>
          {e?.code && e.code !== "error" && <p className="mt-1 font-mono text-xs text-red-500">{e.code}</p>}
          <div className="mt-3 flex gap-2">
            {onRetry && <Button variant="secondary" onClick={onRetry}>Try again</Button>}
            {needsSettings && <Link to="/settings" className="inline-flex items-center rounded-lg px-3.5 py-2 text-sm font-medium text-red-800 ring-1 ring-red-300 hover:bg-red-100">Open Settings</Link>}
          </div>
        </div>
      </div>
    </div>
  );
}

/** Inline banner for a failed mutation. Revision conflicts get a dedicated message and a reload action. */
export function MutationError({ error, onReload }: { error: unknown; onReload?: () => void }) {
  if (!error) return null;
  const e = error instanceof ApiError ? error : null;
  const issues = e?.issues ?? [];
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
      {e?.isRevisionConflict ? (
        <p>This case was changed by someone else (now at revision {e.currentRevision}). Reload to see the latest data, then repeat your change.
          {onReload && <button className="ml-2 font-medium underline" onClick={onReload}>Reload</button>}</p>
      ) : e?.code === "llm_not_configured" ? (
        <p>The AI provider is not configured. Ask the administrator to set the LLM_PRIMARY_* environment variables on the backend and restart it, then try again.</p>
      ) : (
        <>
          <p className="font-medium">{e ? e.message : "Request failed"}
            {e?.status === 409 && onReload && <button className="ml-2 font-medium underline" onClick={onReload}>Reload</button>}</p>
          {issues.length > 1 && (
            <ul className="mt-1 list-disc pl-5">{issues.map((i, n) => <li key={n}>{i.path ? <span className="font-mono text-xs">{i.path}: </span> : null}{i.message}</li>)}</ul>
          )}
        </>
      )}
    </div>
  );
}

export function EmptyState({ title, description, action, icon }: { title: string; description?: string; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white px-6 py-12 text-center">
      <div className="mb-3 text-slate-400">{icon ?? <Inbox className="h-8 w-8" aria-hidden />}</div>
      <p className="text-sm font-semibold text-slate-900">{title}</p>
      {description && <p className="mt-1 max-w-md text-sm text-slate-500">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ComingSoon({ title, description, endpoint }: { title: string; description: string; endpoint?: string }) {
  return (
    <div data-testid="coming-soon" className="rounded-xl border border-dashed border-brand-200 bg-brand-50/50 p-6">
      <div className="flex items-start gap-3">
        <Clock className="mt-0.5 h-5 w-5 text-brand-600" aria-hidden />
        <div>
          <p className="text-sm font-semibold text-slate-900">{title} <Badge tone="indigo">Coming soon</Badge></p>
          <p className="mt-1 text-sm text-slate-600">{description}</p>
          {endpoint && <p className="mt-2 text-xs text-slate-500">Waiting for backend API: <code className="rounded bg-white px-1.5 py-0.5 font-mono">{endpoint}</code></p>}
        </div>
      </div>
    </div>
  );
}

export function SuccessNote({ children }: { children: ReactNode }) {
  return (
    <div role="status" className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">
      <CheckCircle2 className="h-4 w-4" aria-hidden /> {children}
    </div>
  );
}

// ------------------------------------------------------------------ modal
export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    ref.current?.focus();
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/40 p-4 sm:p-8" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby={titleId}
        className={clsx("w-full rounded-xl bg-white shadow-xl outline-none", wide ? "max-w-3xl" : "max-w-xl")}>
        <header className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <h2 id={titleId} className="text-base font-semibold">{title}</h2>
          <button aria-label="Close" onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"><X className="h-5 w-5" /></button>
        </header>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}

export function ConfirmDialog({ title, message, confirmLabel, onConfirm, onClose, loading, error, danger = true }: {
  title: string; message: ReactNode; confirmLabel: string; onConfirm: () => void; onClose: () => void; loading?: boolean; error?: unknown; danger?: boolean;
}) {
  return (
    <Modal title={title} onClose={onClose}>
      <div className="space-y-4">
        <div className="text-sm text-slate-600">{message}</div>
        <MutationError error={error} />
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant={danger ? "danger" : "primary"} loading={loading} onClick={onConfirm}>{confirmLabel}</Button>
        </div>
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ form fields
const control = "block w-full rounded-lg border-0 px-3 py-2 text-sm text-slate-900 shadow-sm ring-1 ring-inset ring-slate-300 placeholder:text-slate-400 focus:ring-2 focus:ring-brand-500 disabled:bg-slate-50 disabled:text-slate-500";
function FieldShell({ id, label: text, hint, error, required, children }: { id: string; label: string; hint?: string; error?: string; required?: boolean; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-700">{text}{required && <span className="text-red-500"> *</span>}</label>
      {children}
      {hint && !error && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
      {error && <p role="alert" className="mt-1 text-xs text-red-600">{error}</p>}
    </div>
  );
}
type Common = { label: string; hint?: string; error?: string };
export function TextField({ label: l, hint, error, required, ...rest }: Common & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return <FieldShell id={id} label={l} hint={hint} error={error} required={required}>
    <input id={id} {...rest} required={required} aria-invalid={!!error} className={clsx(control, error && "ring-red-400")} /></FieldShell>;
}
export function TextArea({ label: l, hint, error, required, ...rest }: Common & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const id = useId();
  return <FieldShell id={id} label={l} hint={hint} error={error} required={required}>
    <textarea id={id} rows={3} {...rest} required={required} aria-invalid={!!error} className={clsx(control, error && "ring-red-400")} /></FieldShell>;
}
export function SelectField({ label: l, hint, error, required, options, placeholder, ...rest }:
  Common & { options: readonly string[] | { value: string; label: string }[]; placeholder?: string } & SelectHTMLAttributes<HTMLSelectElement>) {
  const id = useId();
  const opts = (options as readonly (string | { value: string; label: string })[]).map((o) => typeof o === "string" ? { value: o, label: label(o) } : o);
  return <FieldShell id={id} label={l} hint={hint} error={error} required={required}>
    <select id={id} {...rest} required={required} aria-invalid={!!error} className={clsx(control, error && "ring-red-400")}>
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {opts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select></FieldShell>;
}
export function CheckboxField({ label: l, hint, ...rest }: { label: string; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div className="flex items-start gap-2">
      <input id={id} type="checkbox" {...rest} className="mt-0.5 h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500" />
      <div><label htmlFor={id} className="text-sm font-medium text-slate-700">{l}</label>{hint && <p className="text-xs text-slate-500">{hint}</p>}</div>
    </div>
  );
}

// ------------------------------------------------------------------ table
export function Table({ children, caption }: { children: ReactNode; caption?: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        {children}
      </table>
    </div>
  );
}
export const Th = ({ children, className }: { children?: ReactNode; className?: string }) =>
  <th scope="col" className={clsx("whitespace-nowrap px-3 py-2.5 text-left text-xs font-semibold uppercase tracking-wide text-slate-500", className)}>{children}</th>;
export const Td = ({ children, className }: { children?: ReactNode; className?: string }) =>
  <td className={clsx("px-3 py-3 align-top text-slate-700", className)}>{children}</td>;
