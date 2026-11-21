import { Outlet } from "react-router";

import Sidebar from "@/components/layout/Sidebar";
import Topbar from "@/components/layout/Topbar";

/**
 * The outer chrome: sidebar on the left, topbar on top, main content below.
 * All route components render inside <Outlet /> here.
 */
export default function AppShell() {
  return (
    <div className="flex h-full min-h-screen bg-[var(--color-background)] text-[var(--color-foreground)]">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-7xl px-4 py-6 md:px-6 lg:px-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
