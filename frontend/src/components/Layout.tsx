import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import clsx from "clsx";
import { BookMarked, Briefcase, KeyRound, LayoutDashboard, Lightbulb, Menu, PlusCircle, Settings, X } from "lucide-react";
import { useSettings } from "../lib/settings";

const nav = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/cases", label: "Business Cases", icon: Briefcase },
  { to: "/create", label: "Create Business Case", icon: PlusCircle },
  { to: "/reference", label: "Reference", icon: BookMarked },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function Layout() {
  const [open, setOpen] = useState(false);
  const { apiKey } = useSettings();
  const links = (
    <nav aria-label="Main" className="space-y-1 px-3 pb-6">
      {nav.map(({ to, label, icon: Icon, ...rest }) => (
        <NavLink key={to} to={to} end={"end" in rest ? rest.end : undefined} onClick={() => setOpen(false)}
          className={({ isActive }) => clsx("flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition",
            isActive ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900")}>
          <Icon className="h-4 w-4" aria-hidden /> {label}
        </NavLink>
      ))}
    </nav>
  );
  const brand = (
    <div className="flex items-center gap-2 px-6 py-5 text-slate-900">
      <Lightbulb className="h-5 w-5 text-brand-600" aria-hidden />
      <div><p className="text-sm font-semibold leading-tight">Business Case Builder</p><p className="text-xs text-slate-500">POC 6</p></div>
    </div>
  );
  return (
    <div className="min-h-screen lg:flex">
      <aside className="hidden w-60 shrink-0 border-r border-slate-200 bg-white lg:block">{brand}{links}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-slate-900/40" onClick={() => setOpen(false)} />
          <aside className="relative h-full w-64 bg-white">
            <button aria-label="Close menu" className="absolute right-3 top-4 text-slate-500" onClick={() => setOpen(false)}><X className="h-5 w-5" /></button>
            {brand}{links}
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200 bg-white/90 px-4 py-3 backdrop-blur sm:px-6 lg:hidden">
          <button aria-label="Open menu" className="rounded p-1.5 text-slate-600 hover:bg-slate-100" onClick={() => setOpen(true)}><Menu className="h-5 w-5" /></button>
          <span className="text-sm font-semibold text-slate-900">Business Case Builder</span>
        </header>
        {!apiKey && (
          <div role="status" className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800 sm:px-6">
            <KeyRound className="h-4 w-4" aria-hidden /> No API key configured. <NavLink to="/settings" className="font-medium underline">Open Settings</NavLink>
          </div>
        )}
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 lg:px-8"><Outlet /></main>
      </div>
    </div>
  );
}
