import { Routes, Route, Navigate } from "react-router";

import AppShell from "@/components/layout/AppShell";
import AuthGate from "@/components/common/AuthGate";
import Dashboard from "@/pages/Dashboard";
import Login from "@/pages/Login";
import Projects from "@/pages/Projects";
import ProjectDetail from "@/pages/ProjectDetail";
import Suppliers from "@/pages/Suppliers";
import Documents from "@/pages/Documents";
import Review from "@/pages/Review";
import NotFound from "@/pages/NotFound";

export default function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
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
