import { useSyncExternalStore } from "react";

/**
 * Connection settings.
 *  - API key: sessionStorage only (cleared when the tab closes), never localStorage, never in a URL, never logged.
 *    Anyone who can open this browser session can read it; the Phase 1 model assumes a trusted network (system-architecture.md section 9).
 *  - Base URL and actor name are not secrets: localStorage.
 *  - The Supabase service-role key and database URL are backend-only and are never requested or stored here.
 */
const KEY = "poc6.apiKey";
const URL_KEY = "poc6.apiBaseUrl";
const ACTOR = "poc6.actor";
const SELECTED = "poc6.selectedCase";
const ADMIN = "poc6.adminTools";

const listeners = new Set<() => void>();
let version = 0;
const emit = () => { version++; listeners.forEach((l) => l()); };

export const getApiKey = () => sessionStorage.getItem(KEY) ?? "";
export const getBaseUrl = () => (localStorage.getItem(URL_KEY) ?? "").trim().replace(/\/+$/, "");
export const getActor = () => localStorage.getItem(ACTOR) ?? "";
export const getAdminTools = () => localStorage.getItem(ADMIN) === "true";
export function setAdminTools(on: boolean) { on ? localStorage.setItem(ADMIN, "true") : localStorage.removeItem(ADMIN); emit(); }
export const getSelectedCaseId = () => localStorage.getItem(SELECTED) ?? "";

export function saveSettings(v: { apiKey?: string; baseUrl?: string; actor?: string }) {
  if (v.apiKey !== undefined) v.apiKey ? sessionStorage.setItem(KEY, v.apiKey.trim()) : sessionStorage.removeItem(KEY);
  if (v.baseUrl !== undefined) v.baseUrl.trim() ? localStorage.setItem(URL_KEY, v.baseUrl.trim()) : localStorage.removeItem(URL_KEY);
  if (v.actor !== undefined) v.actor.trim() ? localStorage.setItem(ACTOR, v.actor.trim()) : localStorage.removeItem(ACTOR);
  emit();
}
export function clearApiKey() { sessionStorage.removeItem(KEY); emit(); }
export function setSelectedCaseId(id: string) { id ? localStorage.setItem(SELECTED, id) : localStorage.removeItem(SELECTED); emit(); }

export function useSettingsVersion() {
  return useSyncExternalStore((cb) => { listeners.add(cb); return () => listeners.delete(cb); }, () => version);
}
export function useSettings() {
  useSettingsVersion();
  return { apiKey: getApiKey(), baseUrl: getBaseUrl(), actor: getActor(), selectedCaseId: getSelectedCaseId(), adminTools: getAdminTools() };
}
