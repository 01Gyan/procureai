import { Routes, Route, Navigate } from "react-router";

import AppShell from "@/components/layout/AppShell";
import AuthGate from "@/components/common/AuthGate";
import AdminGate from "@/components/common/AdminGate";
import Dashboard from "@/pages/Dashboard";
import Login from "@/pages/Login";
import Projects from "@/pages/Projects";
import ProjectDetail from "@/pages/ProjectDetail";
import ProjectReport from "@/pages/ProjectReport";
import Account from "@/pages/Account";
import Suppliers from "@/pages/Suppliers";
import Documents from "@/pages/Documents";
import Quotations from "@/pages/Quotations";
import Exceptions from "@/pages/Exceptions";
import Review from "@/pages/Review";
import AuditHistory from "@/pages/AuditHistory";
import InviteAccept from "@/pages/InviteAccept";
import NotFound from "@/pages/NotFound";
import Register from "@/pages/Register";
import RegisterSubmitted from "@/pages/RegisterSubmitted";
import SupplierShell from "@/components/layout/SupplierShell";
import SupplierDashboard from "@/pages/supplier/SupplierDashboard";
import SupplierInvitations from "@/pages/supplier/SupplierInvitations";
import SupplierProjects from "@/pages/supplier/SupplierProjects";
import SupplierQuotations from "@/pages/supplier/SupplierQuotations";
import SupplierClarifications from "@/pages/supplier/SupplierClarifications";
import SupplierCommitments from "@/pages/supplier/SupplierCommitments";
import SupplierProfile from "@/pages/supplier/SupplierProfile";
import SupplierOpportunity from "@/pages/SupplierOpportunity";
import AdminHome from "@/pages/admin/AdminHome";
import Invitations from "@/pages/admin/Invitations";
import PlatformAudit from "@/pages/admin/PlatformAudit";
import AdminProjects from "@/pages/admin/AdminProjects";
import AdminProjectDetail from "@/pages/admin/AdminProjectDetail";
import PlatformSettings from "@/pages/admin/PlatformSettings";
import Organizations from "@/pages/admin/Organizations";
import Registrations from "@/pages/admin/Registrations";
import Users from "@/pages/admin/Users";

export default function AppRoutes() {
  return (
    <Routes>
      {/* Public auth pages — never wrapped by AuthGate or AdminGate. */}
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/register/submitted" element={<RegisterSubmitted />} />
      <Route path="/invitations/:token" element={<InviteAccept />} />
      {/* Old admin sign-in URL: kept so bookmarks work, but every role now
          signs in on the single /login page. */}
      <Route path="/admin/login" element={<Navigate to="/login" replace />} />

      {/* Platform Admin workspace. AdminGate performs the strict role
          check and redirects (/login on 401, / on wrong role). It
          is deliberately NOT under AuthGate — a V2 admin session does
          not use the V1 legacy gate. */}
      <Route
        path="/admin"
        element={
          <AdminGate>
            <AdminHome />
          </AdminGate>
        }
      />
      <Route
        path="/admin/organizations"
        element={
          <AdminGate>
            <Organizations />
          </AdminGate>
        }
      />
      <Route
        path="/admin/users"
        element={
          <AdminGate superOnly>
            <Users />
          </AdminGate>
        }
      />
      <Route
        path="/admin/audit"
        element={
          <AdminGate superOnly>
            <PlatformAudit />
          </AdminGate>
        }
      />
      <Route
        path="/admin/projects"
        element={
          <AdminGate superOnly>
            <AdminProjects />
          </AdminGate>
        }
      />
      <Route
        path="/admin/projects/:projectId"
        element={
          <AdminGate superOnly>
            <AdminProjectDetail />
          </AdminGate>
        }
      />
      <Route
        path="/admin/settings"
        element={
          <AdminGate superOnly>
            <PlatformSettings />
          </AdminGate>
        }
      />
      <Route
        path="/admin/registrations"
        element={
          <AdminGate>
            <Registrations />
          </AdminGate>
        }
      />
      <Route
        path="/admin/invitations"
        element={
          <AdminGate>
            <Invitations />
          </AdminGate>
        }
      />

      {/* Supplier workspace: supplier roles only; others go to their home. */}
      <Route
        element={
          <AuthGate workspace="supplier">
            <SupplierShell />
          </AuthGate>
        }
      >
        <Route path="/supplier" element={<SupplierDashboard />} />
        <Route path="/supplier/invitations" element={<SupplierInvitations />} />
        <Route path="/supplier/projects" element={<SupplierProjects />} />
        <Route path="/supplier/quotations" element={<SupplierQuotations />} />
        <Route path="/supplier/clarifications" element={<SupplierClarifications />} />
        <Route path="/supplier/commitments" element={<SupplierCommitments />} />
        <Route path="/supplier/profile" element={<SupplierProfile />} />
        <Route path="/supplier/opportunities/:accessId" element={<SupplierOpportunity />} />
      </Route>

      {/* Procurement report: buyer-authed but outside AppShell so it prints
          clean. Reachable from the project's Evaluation & decision section. */}
      <Route
        path="/projects/:id/report"
        element={
          <AuthGate workspace="buyer">
            <ProjectReport />
          </AuthGate>
        }
      />

      {/* Buyer business workspace. Supplier and Platform Admin sessions are
          sent to their own workspace instead. */}
      <Route
        element={
          <AuthGate workspace="buyer">
            <AppShell />
          </AuthGate>
        }
      >
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/projects" element={<Projects />} />
        <Route path="/projects/:id" element={<ProjectDetail />} />
        <Route path="/suppliers" element={<Suppliers />} />
        <Route path="/documents" element={<Documents />} />
        <Route path="/quotations" element={<Quotations />} />
        <Route path="/exceptions" element={<Exceptions />} />
        <Route path="/review" element={<Review />} />
        <Route path="/account" element={<Account />} />
        <Route path="/audit" element={<AuditHistory />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
