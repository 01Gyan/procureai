import { Routes, Route, Navigate } from "react-router";

import AppShell from "@/components/layout/AppShell";
import AuthGate from "@/components/common/AuthGate";
import AdminGate from "@/components/common/AdminGate";
import Dashboard from "@/pages/Dashboard";
import Login from "@/pages/Login";
import Projects from "@/pages/Projects";
import ProjectDetail from "@/pages/ProjectDetail";
import Suppliers from "@/pages/Suppliers";
import Documents from "@/pages/Documents";
import Review from "@/pages/Review";
import NotFound from "@/pages/NotFound";
import AdminLogin from "@/pages/admin/AdminLogin";
import AdminHome from "@/pages/admin/AdminHome";
import Organizations from "@/pages/admin/Organizations";

export default function AppRoutes() {
  return (
    <Routes>
      {/* Public auth pages — never wrapped by AuthGate or AdminGate. */}
      <Route path="/login" element={<Login />} />
      <Route path="/admin/login" element={<AdminLogin />} />

      {/* Platform Admin workspace. AdminGate performs the strict role
          check and redirects (/admin/login on 401, / on wrong role). It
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

      {/* Business workspace — unchanged from pre-3.6a. */}
      <Route
        element={
          <AuthGate>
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
        <Route path="/review" element={<Review />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
