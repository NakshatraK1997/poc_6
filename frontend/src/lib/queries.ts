import { useEffect } from "react";
import { QueryClient, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, requestFile, upload } from "./api";
import type {
  AgentName, AgentRun, Approval, ApplyAgentResult, Authority, LibraryInfo, LlmUsageResult, PipelineRun, ReferenceFilters, ReferenceRow, ReviewStatus, Risk, Scenario, SensitivityOut,
  AnalysisOut, ApplyResult, ImportItem, Integration, Poc4Document, Poc4Preview, PocImport, PocImportSummary, ReportFormat, ReportOut,
  Assumption, BenefitItem, BusinessCase, CaseDetail, CaseInput, CaseSummary, Collection, CostItem, ItemStatus, Page,
} from "./types";

export const queryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        // No retry on client/auth/validation errors; one retry for network blips only.
        retry: (count, err) => err instanceof ApiError && err.code === "client.network" && count < 1,
        refetchOnWindowFocus: false,
      },
    },
  });

export type CaseFilters = { status?: string; mode?: string; q?: string };
const base = (id: string) => ["case", id] as const;

// ------------------------------------------------------------------ reads
export function useCaseList(filters: CaseFilters, limit = 50) {
  return useInfiniteQuery({
    queryKey: ["cases", filters, limit],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => api.get<Page<CaseSummary>>("/business-cases", { ...filters, limit, cursor: pageParam }),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useCase(id: string | undefined, include?: string) {
  return useQuery({
    queryKey: [...base(id ?? ""), "detail", include ?? ""],
    queryFn: () => api.get<CaseDetail>(`/business-cases/${id}`, { include }),
    enabled: !!id,
  });
}

async function fetchAll<T>(path: string): Promise<T[]> {
  const out: T[] = [];
  let cursor: string | null | undefined;
  do {
    const page = await api.get<Page<T>>(path, { limit: 200, cursor });
    out.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return out;
}

export function useCollection<T>(caseId: string | undefined, collection: Collection) {
  return useQuery({
    queryKey: [...base(caseId ?? ""), collection],
    queryFn: () => fetchAll<T>(`/business-cases/${caseId}/${collection}`),
    enabled: !!caseId,
  });
}
export const useCosts = (id?: string) => useCollection<CostItem>(id, "cost-items");
export const useBenefits = (id?: string) => useCollection<BenefitItem>(id, "benefit-items");
export const useAssumptions = (id?: string) => useCollection<Assumption>(id, "assumptions");
export const useInputs = (id?: string) => useCollection<CaseInput>(id, "inputs");
export const useRisks = (id?: string) => useCollection<Risk>(id, "risks");
export const useScenarios = (id?: string) => useCollection<Scenario>(id, "scenarios");

// ------------------------------------------------------------------ revision control
/** The case revision every mutation must send as expected_revision (FR-3). Read from the freshest cached case, else fetched. */
export async function currentRevision(qc: QueryClient, caseId: string): Promise<number> {
  const detail = await qc.fetchQuery({
    queryKey: [...base(caseId), "detail", ""],
    queryFn: () => api.get<CaseDetail>(`/business-cases/${caseId}`),
    staleTime: 0, // always confirm the revision before writing; the server still rejects a stale one with 409
  });
  return detail.revision;
}

const refresh = (qc: QueryClient, caseId?: string) => {
  qc.invalidateQueries({ queryKey: ["cases"] });
  if (caseId) qc.invalidateQueries({ queryKey: base(caseId) });
};

// ------------------------------------------------------------------ case mutations
export function useCreateCase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post<BusinessCase>("/business-cases", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cases"] }),
  });
}
export function usePatchCase(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: Record<string, unknown>) =>
      api.patch<BusinessCase>(`/business-cases/${caseId}`, { ...body, expected_revision: await currentRevision(qc, caseId) }),
    onSettled: () => refresh(qc, caseId),
  });
}
export function useArchiveCase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (caseId: string) => api.delete<void>(`/business-cases/${caseId}`, { expected_revision: await currentRevision(qc, caseId) }),
    onSettled: (_d, _e, caseId) => refresh(qc, caseId),
  });
}
export function useDeleteCase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (caseId: string) =>
      api.delete<void>(`/business-cases/${caseId}`, { hard: true, expected_revision: await currentRevision(qc, caseId) }),
    onSettled: (_d, _e, caseId) => { qc.removeQueries({ queryKey: base(caseId) }); qc.invalidateQueries({ queryKey: ["cases"] }); },
  });
}

// ------------------------------------------------------------------ item mutations (one hook set for all four collections)
export function useItemMutations<T extends { id: string }>(caseId: string, collection: Collection) {
  const qc = useQueryClient();
  const path = `/business-cases/${caseId}/${collection}`;
  const settle = () => refresh(qc, caseId);
  return {
    create: useMutation({
      mutationFn: async (body: Record<string, unknown>) => api.post<T>(path, { ...body, expected_revision: await currentRevision(qc, caseId) }),
      onSettled: settle,
    }),
    update: useMutation({
      mutationFn: async (v: { id: string; body: Record<string, unknown> }) =>
        api.patch<T>(`${path}/${v.id}`, { ...v.body, expected_revision: await currentRevision(qc, caseId) }),
      onSettled: settle,
    }),
    remove: useMutation({
      mutationFn: async (id: string) => api.delete<void>(`${path}/${id}`, { expected_revision: await currentRevision(qc, caseId) }),
      onSettled: settle,
    }),
    review: useMutation({
      mutationFn: async (decisions: { id: string; status: Exclude<ItemStatus, "proposed"> }[]) =>
        api.post<{ items: T[]; revision: number }>(`${path}/review`, { decisions, expected_revision: await currentRevision(qc, caseId) }),
      onSettled: settle,
    }),
  };
}


// ------------------------------------------------------------------ document upload (Stage 1)
export interface DocumentUploadResult {
  document: { id: string; filename: string; file_type: string; status: "extracted" | "failed"; detail: string };
  extracted: string[]; missing: string[];
}
export function useUploadDocument(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => upload<DocumentUploadResult>(`/business-cases/${caseId}/documents`, file),
    onSettled: () => refresh(qc, caseId),
  });
}

// ------------------------------------------------------------------ POC 4 integration
export const useIntegrations = () => useQuery({ queryKey: ["integrations"], queryFn: () => api.get<{ items: Integration[] }>("/integrations"), retry: false });
export const usePoc4Documents = (enabled: boolean) =>
  useQuery({ queryKey: ["poc4", "documents"], queryFn: () => api.get<{ items: Poc4Document[] }>("/integrations/poc4/documents"), enabled, retry: false });
export const usePoc4Preview = (analysisId: string | null) =>
  useQuery({ queryKey: ["poc4", "preview", analysisId], queryFn: () => api.get<Poc4Preview>(`/integrations/poc4/analyses/${analysisId}/preview`), enabled: !!analysisId, retry: false, staleTime: 0 });
export const useImports = (caseId?: string) =>
  useQuery({ queryKey: [...base(caseId ?? ""), "imports"], queryFn: () => api.get<{ items: PocImportSummary[] }>(`/business-cases/${caseId}/imports`), enabled: !!caseId });
export const useImport = (caseId?: string, importId?: string | null) =>
  useQuery({ queryKey: [...base(caseId ?? ""), "import", importId], queryFn: () => api.get<PocImport>(`/business-cases/${caseId}/imports/${importId}`), enabled: !!caseId && !!importId });

export function useCreateImport(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (analysisId: string) => api.post<PocImport>(`/business-cases/${caseId}/imports`, { source_system: "poc4", source_ref: { analysis_id: analysisId } }),
    onSettled: () => refresh(qc, caseId),
  });
}
export function useReviewImportItem(caseId: string, importId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { itemId: string; decision?: "accepted" | "rejected"; current_value?: Record<string, unknown> }) =>
      api.patch<ImportItem>(`/business-cases/${caseId}/imports/${importId}/items/${v.itemId}`, { decision: v.decision, current_value: v.current_value }),
    onSettled: () => qc.invalidateQueries({ queryKey: [...base(caseId), "import", importId] }),
  });
}
export function useApplyImport(caseId: string, importId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => api.post<ApplyResult>(`/business-cases/${caseId}/imports/${importId}/apply`, { expected_revision: await currentRevision(qc, caseId) }),
    onSettled: () => refresh(qc, caseId),
  });
}

// ------------------------------------------------------------------ financial analysis (existing Stage 3 API)
export function useAnalysis(caseId?: string) {
  return useQuery({
    queryKey: [...base(caseId ?? ""), "analysis"],
    queryFn: async () => {
      try { return await api.get<AnalysisOut>(`/business-cases/${caseId}/analysis`); }
      catch (e) { if (e instanceof ApiError && e.status === 404) return null; throw e; } // 404 = not run yet, an empty state rather than an error
    },
    enabled: !!caseId,
  });
}
export function useRunAnalysis(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => api.post<AnalysisOut>(`/business-cases/${caseId}/analysis`, { expected_revision: await currentRevision(qc, caseId) }),
    onSettled: () => refresh(qc, caseId),
  });
}

// ------------------------------------------------------------------ reports
const ACTIVE = ["queued", "generating"];
export const useReports = (caseId?: string) =>
  useQuery({
    queryKey: [...base(caseId ?? ""), "reports"], queryFn: () => api.get<{ items: ReportOut[] }>(`/business-cases/${caseId}/reports`), enabled: !!caseId,
    refetchInterval: (q) => (q.state.data?.items.some((r) => ACTIVE.includes(r.status)) ? 3000 : false),
  });
/** Polls every 3 s while the report is queued or generating (matches the backend's Retry-After). */
export const useReport = (reportId?: string | null) =>
  useQuery({
    queryKey: ["report", reportId], queryFn: () => api.get<ReportOut>(`/reports/${reportId}`), enabled: !!reportId,
    refetchInterval: (q) => (q.state.data && ACTIVE.includes(q.state.data.status) ? 3000 : false),
  });
export function useCreateReport(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { includeNarrative: boolean; formats?: ReportFormat[] }) =>
      api.post<{ id: string; status: string }>(`/business-cases/${caseId}/reports`, { include_narrative: v.includeNarrative, formats: v.formats ?? ["md", "json"], expected_revision: await currentRevision(qc, caseId) }),
    onSettled: () => refresh(qc, caseId),
  });
}
const reportAction = (qc: ReturnType<typeof useQueryClient>, caseId: string, reportId: string) => ({
  onSettled: () => { qc.invalidateQueries({ queryKey: ["report", reportId] }); refresh(qc, caseId); },
});
export function useRetryReport(caseId: string, reportId: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.post<{ id: string }>(`/reports/${reportId}/retry`), ...reportAction(qc, caseId, reportId) });
}
export function useFinalizeReport(caseId: string, reportId: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.post<ReportOut>(`/reports/${reportId}/finalize`), ...reportAction(qc, caseId, reportId) });
}
export function useApproveReport(caseId: string, reportId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { approverName: string; comment?: string }) =>
      api.post<{ approval: Approval; report_id: string; report_status: string }>(`/business-cases/${caseId}/approvals`, { report_id: reportId, approver_name: v.approverName, comment: v.comment || null }),
    ...reportAction(qc, caseId, reportId),
  });
}
export function useDownloadReport(reportId: string) {
  return useMutation({
    mutationFn: async (format: ReportFormat) => {
      const { blob, filename } = await requestFile(`/reports/${reportId}/download`, { format }, `business-case-report.${format}`);
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(href), 0);
    },
  });
}

// ------------------------------------------------------------------ workflow status, sign-off (read-only)
export const useReviewStatus = (caseId?: string) =>
  useQuery({ queryKey: [...base(caseId ?? ""), "review-status"], queryFn: () => api.get<ReviewStatus>(`/business-cases/${caseId}/review-status`), enabled: !!caseId });
export const useAuthority = () => useQuery({ queryKey: ["approvals", "authority"], queryFn: () => api.get<Authority>("/approvals/authority") });

// ------------------------------------------------------------------ AI pipeline and agent runs
const RUNNING = ["queued", "running"];
/** Pipelines for a case; polls every 3 s only while one of them is queued or running. */
export const usePipelines = (caseId?: string) =>
  useQuery({
    queryKey: [...base(caseId ?? ""), "pipelines"], queryFn: () => api.get<{ items: PipelineRun[] }>(`/business-cases/${caseId}/pipeline-runs`, { limit: 20 }), enabled: !!caseId,
    refetchInterval: (q) => (q.state.data?.items.some((p) => RUNNING.includes(p.status)) ? 3000 : false),
  });
/** Polls every 3 s while queued/running, then stops (awaiting_review is a human checkpoint, not polled). Refreshes case data once it settles. */
export function usePipeline(caseId: string, id?: string | null) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["pipeline", id], queryFn: () => api.get<PipelineRun>(`/pipeline-runs/${id}`), enabled: !!id,
    refetchInterval: (query) => (query.state.data && RUNNING.includes(query.state.data.status) ? 3000 : false),
  });
  const status = q.data?.status;
  useEffect(() => { if (status && !RUNNING.includes(status)) refresh(qc, caseId); }, [status, caseId]); // eslint-disable-line react-hooks/exhaustive-deps
  return q;
}
export const useAgentRuns = (caseId?: string) =>
  useQuery({
    queryKey: [...base(caseId ?? ""), "agent-runs"], queryFn: () => api.get<{ items: AgentRun[] }>(`/business-cases/${caseId}/agent-runs`, { limit: 50 }), enabled: !!caseId,
    refetchInterval: (q) => (q.state.data?.items.some((r) => RUNNING.includes(r.status)) ? 3000 : false),
  });
export const useAgentRun = (id?: string | null) =>
  useQuery({
    queryKey: ["agent-run", id], queryFn: () => api.get<AgentRun>(`/agent-runs/${id}`), enabled: !!id,
    refetchInterval: (q) => (q.state.data && RUNNING.includes(q.state.data.status) ? 3000 : false),
  });

export type PipelineStartBody = { agents?: AgentName[]; from_agent?: AgentName };
const pipelineSettled = (qc: ReturnType<typeof useQueryClient>, caseId: string, id?: string) => () => {
  if (id) qc.invalidateQueries({ queryKey: ["pipeline", id] });
  refresh(qc, caseId);
};
export function useStartPipeline(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    // pause_after_scoper keeps the human scope checkpoint; auto_accept is deliberately never sent (proposals always need a human decision).
    mutationFn: async (v: PipelineStartBody) =>
      api.post<{ id: string; status: string }>(`/business-cases/${caseId}/pipeline-runs`, { ...v, options: { pause_after_scoper: true }, expected_revision: await currentRevision(qc, caseId) }),
    onSettled: pipelineSettled(qc, caseId),
  });
}
export function useResumePipeline(caseId: string, id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { scope_summary?: string; out_of_scope?: string; overwrite_scope?: boolean }) =>
      api.post<{ id: string; status: string }>(`/pipeline-runs/${id}/resume`, { ...v, expected_revision: await currentRevision(qc, caseId) }),
    onSettled: pipelineSettled(qc, caseId, id),
  });
}
export function useCancelPipeline(caseId: string, id: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.post<PipelineRun>(`/pipeline-runs/${id}/cancel`), onSettled: pipelineSettled(qc, caseId, id) });
}
export function useRetryPipeline(caseId: string, id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => api.post<{ id: string; status: string }>(`/pipeline-runs/${id}/retry`, { expected_revision: await currentRevision(qc, caseId) }),
    onSettled: pipelineSettled(qc, caseId, id),
  });
}
export function useStartAgentRun(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (agent: AgentName) =>
      api.post<{ id: string; status: string }>(`/business-cases/${caseId}/agent-runs`, { agent, expected_revision: await currentRevision(qc, caseId) }),
    onSettled: () => refresh(qc, caseId),
  });
}
/** Sends a succeeded run's proposals to review as "proposed". The body never carries auto_accept; Scoper runs need confirm_scope. */
export function useApplyAgentRun(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; scope?: { scope_summary?: string; out_of_scope?: string; overwrite_scope?: boolean } }) =>
      api.post<ApplyAgentResult>(`/agent-runs/${v.id}/apply`, v.scope ? { confirm_scope: true, ...v.scope } : {}),
    onSettled: (_d, _e, v) => { qc.invalidateQueries({ queryKey: ["agent-run", v.id] }); refresh(qc, caseId); },
  });
}

// ------------------------------------------------------------------ sensitivity
export const useSensitivity = (analysisId?: string) =>
  useQuery({ queryKey: ["analysis", analysisId, "sensitivity"], queryFn: () => api.get<{ items: SensitivityOut[] }>(`/analyses/${analysisId}/sensitivity`), enabled: !!analysisId });

// ------------------------------------------------------------------ reference data libraries and calculator
export const useLibraries = () =>
  useQuery({ queryKey: ["reference", "libraries"], queryFn: () => api.get<{ items: LibraryInfo[]; notice: string }>("/reference-data/libraries") });
export const useReferenceList = (f: ReferenceFilters, enabled = true) =>
  useQuery({
    queryKey: ["reference", "list", f], enabled,
    queryFn: () => api.get<{ items: ReferenceRow[]; total: number }>("/reference-data", { ...f, limit: 200 }),
  });
const refreshReference = (qc: ReturnType<typeof useQueryClient>) => qc.invalidateQueries({ queryKey: ["reference"] });
export function useReferenceMutations() {
  const qc = useQueryClient();
  const settled = () => refreshReference(qc);
  return {
    create: useMutation({ mutationFn: (body: Record<string, unknown>) => api.post<ReferenceRow>("/reference-data", body), onSettled: settled }),
    update: useMutation({ mutationFn: (v: { id: string; body: Record<string, unknown> }) => api.patch<ReferenceRow>(`/reference-data/${v.id}`, v.body), onSettled: settled }),
    verify: useMutation({ mutationFn: (v: { id: string; verified: boolean }) => api.post<ReferenceRow>(`/reference-data/${v.id}/verification`, { verified: v.verified }), onSettled: settled }),
    importRows: useMutation({ mutationFn: (items: unknown[]) => api.post<{ created: number; items: ReferenceRow[] }>("/reference-data/import", { items }), onSettled: settled }),
  };
}
export const useLlmUsage = () => useMutation({ mutationFn: (body: Record<string, unknown>) => api.post<LlmUsageResult>("/calculators/llm-usage", body) });

/** Refetch everything cached for one case (offered after a conflict). */
export function useReloadCase(caseId: string) {
  const qc = useQueryClient();
  return () => { refresh(qc, caseId); };
}
