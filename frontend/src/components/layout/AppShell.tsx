import { useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router";

import Sidebar from "@/components/layout/Sidebar";
import Topbar from "@/components/layout/Topbar";

/**
 * The buyer chrome: sidebar on the left (a drawer below md), topbar on top,
 * main content below. All buyer route components render inside <Outlet />.
 */
export default function AppShell() {
  const [navOpen, setNavOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setNavOpen(false), [pathname]);

  return (
    <div className="flex h-full min-h-screen bg-[var(--color-background)] text-[var(--color-foreground)]">
      <Sidebar open={navOpen} onClose={() => setNavOpen(false)} />
      {navOpen && (
        <div
          aria-hidden="true"
          className="fixed inset-0 z-30 bg-[var(--ink-900)]/30 md:hidden"
          onClick={() => setNavOpen(false)}
        />
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar onMenu={() => setNavOpen(true)} />
        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-7xl px-4 py-6 md:px-6 lg:px-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
