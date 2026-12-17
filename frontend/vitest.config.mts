import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Follows node_modules/next/dist/docs/app/guides/testing/vitest.md, except that
// Vite 8's built-in resolve.tsconfigPaths replaces the vite-tsconfig-paths plugin.
export default defineConfig({
  plugins: [react()],
  resolve: {
    tsconfigPaths: true,
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}", "tests/**/*.test.{ts,tsx}"],
    coverage: {
      include: ["src/**"],
      exclude: ["src/api/schema.d.ts", "**/*.test.{ts,tsx}", "**/*.fixture.ts"],
      thresholds: { lines: 80, branches: 80, functions: 80, statements: 80 },
    },
  },
});
