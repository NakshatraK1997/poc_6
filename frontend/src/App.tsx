import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Dashboard } from "./pages/Dashboard";
import { BusinessCases } from "./pages/BusinessCases";
import { CaseDetailPage } from "./pages/CaseDetail";
import { CaseWorkflow } from "./pages/CaseWorkflow";
import { CreateCase } from "./pages/CreateCase";
import { SettingsPage } from "./pages/Settings";
import { Libraries } from "./pages/Libraries";
import { getSelectedCaseId } from "./lib/settings";

// Pages that were separate entries before the five-stage workflow. Old bookmarks land on the stage that now holds the feature.
const LEGACY: Record<string, string> = {
  costs: "analysis", benefits: "analysis", assumptions: "analysis", pipeline: "analysis", review: "analysis",
  import: "input", analysis: "financials", scenarios: "financials", reports: "report", signoff: "report",
};
function LegacyRedirect({ page }: { page: string }) {
  const id = getSelectedCaseId();
  return <Navigate to={id ? `/cases/${id}/${LEGACY[page]}` : "/cases"} replace />;
}

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="cases" element={<BusinessCases />} />
        <Route path="create" element={<CreateCase />} />
        <Route path="cases/:id/details" element={<CaseDetailPage />} />
        <Route path="cases/:id/:stage?" element={<CaseWorkflow />} />
        <Route path="reference" element={<Libraries />} />
        <Route path="libraries" element={<Navigate to="/reference" replace />} />
        <Route path="settings" element={<SettingsPage />} />
        {Object.keys(LEGACY).map((p) => <Route key={p} path={p} element={<LegacyRedirect page={p} />} />)}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
