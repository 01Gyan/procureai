import { defineConfig } from "vitest/config";
import path from "node:path";

// Vitest config lives in its own file because vitest 2.x ships its own
// vendored vite copy whose Plugin<any> type is nominally distinct from the
// direct vite@6 install. Keeping test config off vite.config.ts avoids a
// dual-Plugin-type conflict at `tsc -b` without any `as any` escape.
//
// No vite plugins are declared here: vitest's jsdom runner relies on the
// built-in esbuild JSX transform, not on @vitejs/plugin-react's HMR/
// fast-refresh. tailwindcss has no effect on jsdom-rendered tests.
// resolve.alias mirrors vite.config.ts so tests can import `@/...`.
export default defineConfig({
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
