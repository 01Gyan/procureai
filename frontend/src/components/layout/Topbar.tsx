import { useEffect, useState } from "react";
import { Menu, Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui/button";
import HealthIndicator from "@/components/common/HealthIndicator";

const THEME_KEY = "procureai.theme";
type Theme = "light" | "dark";

function readStoredTheme(): Theme | null {
  try {
    const value = window.localStorage.getItem(THEME_KEY);
    return value === "dark" || value === "light" ? value : null;
  } catch {
    return null;
  }
}

function storeTheme(theme: Theme) {
  try {
    window.localStorage.setItem(THEME_KEY, theme);
  } catch {
    /* ignore quota / private-mode errors */
  }
}

function initialTheme(): Theme {
  const stored = readStoredTheme();
  if (stored) return stored;
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

export default function Topbar({ onMenu }: { onMenu?: () => void }) {
  const [theme, setTheme] = useState<Theme>(() => initialTheme());

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "dark") root.classList.add("dark");
    else root.classList.remove("dark");
    storeTheme(theme);
  }, [theme]);

  return (
    <header className="flex h-14 items-center justify-between border-b border-[var(--rule)] bg-[var(--surface-panel)] px-4">
      <div className="flex items-center gap-3">
        {onMenu && (
          <button
            type="button"
            onClick={onMenu}
            aria-label="Open navigation"
            data-testid="topbar-menu"
            className="rounded-[2px] p-1.5 text-[var(--ink-600)] hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] md:hidden"
          >
            <Menu className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
        <span className="text-[13px] text-[var(--ink-600)]">Procurement workspace</span>
      </div>
      <div className="flex items-center gap-3">
        <HealthIndicator />
        <Button
          variant="ghost"
          size="icon"
          aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
        >
          {theme === "dark" ? (
            <Sun className="h-4 w-4" aria-hidden="true" />
          ) : (
            <Moon className="h-4 w-4" aria-hidden="true" />
          )}
        </Button>
      </div>
    </header>
  );
}
