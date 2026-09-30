import { lazy, Suspense, type ComponentType, type LazyExoticComponent } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { PageLoader } from "./components/ui";
import { useAuth } from "./lib/auth";
import Login from "./pages/Login";

// Route-level code splitting: charts, the workflow graph and the voice playground load on demand.
const pages = {
  Dashboard: lazy(() => import("./pages/Dashboard")),
  Agents: lazy(() => import("./pages/Agents")),
  AgentDetail: lazy(() => import("./pages/AgentDetail")),
  Conversations: lazy(() => import("./pages/Conversations")),
  ConversationDetail: lazy(() => import("./pages/ConversationDetail")),
  Campaigns: lazy(() => import("./pages/Campaigns")),
  CampaignDetail: lazy(() => import("./pages/CampaignDetail")),
  Contacts: lazy(() => import("./pages/Contacts")),
  Calendar: lazy(() => import("./pages/Calendar")),
  Insights: lazy(() => import("./pages/Insights")),
  Executions: lazy(() => import("./pages/Executions")),
  ExecutionDetail: lazy(() => import("./pages/ExecutionDetail")),
  Approvals: lazy(() => import("./pages/Approvals")),
  Templates: lazy(() => import("./pages/Templates")),
  TemplateDetail: lazy(() => import("./pages/TemplateDetail")),
  Integrations: lazy(() => import("./pages/Integrations")),
  ChaosLab: lazy(() => import("./pages/ChaosLab")),
  Audit: lazy(() => import("./pages/Audit")),
  Settings: lazy(() => import("./pages/Settings")),
  System: lazy(() => import("./pages/System")),
};

function page(C: LazyExoticComponent<ComponentType>) {
  return (
    <Suspense fallback={<PageLoader />}>
      <C />
    </Suspense>
  );
}

export default function App() {
  const { session, loading } = useAuth();
  if (loading) {
    return (
      <div className="flex h-full items-center justify-center">
        <PageLoader />
      </div>
    );
  }
  if (!session) {
    return (
      <Routes>
        <Route path="*" element={<Login />} />
      </Routes>
    );
  }
  const p = pages;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={page(p.Dashboard)} />
        <Route path="agents" element={page(p.Agents)} />
        <Route path="agents/:key" element={page(p.AgentDetail)} />
        <Route path="conversations" element={page(p.Conversations)} />
        <Route path="conversations/:id" element={page(p.ConversationDetail)} />
        <Route path="campaigns" element={page(p.Campaigns)} />
        <Route path="campaigns/:id" element={page(p.CampaignDetail)} />
        <Route path="contacts" element={page(p.Contacts)} />
        <Route path="calendar" element={page(p.Calendar)} />
        <Route path="insights" element={page(p.Insights)} />
        <Route path="executions" element={page(p.Executions)} />
        <Route path="executions/:id" element={page(p.ExecutionDetail)} />
        <Route path="approvals" element={page(p.Approvals)} />
        <Route path="templates" element={page(p.Templates)} />
        <Route path="templates/:key" element={page(p.TemplateDetail)} />
        <Route path="integrations" element={page(p.Integrations)} />
        <Route path="chaos" element={page(p.ChaosLab)} />
        <Route path="audit" element={page(p.Audit)} />
        <Route path="settings" element={page(p.Settings)} />
        <Route path="system" element={page(p.System)} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
