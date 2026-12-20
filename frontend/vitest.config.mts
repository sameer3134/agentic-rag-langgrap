import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./", import.meta.url)) } },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    unstubGlobals: true,
    unstubEnvs: true,
    coverage: {
      provider: "v8",
      // Windows reports the same file under two drive-letter casings, so the
      // "include untested files" pass yields phantom 0% duplicates. Every source
      // file is imported by a test, and the thresholds below fail if one stops being.
      all: false,
      include: ["app/**", "components/**", "lib/**", "instrumentation.ts", "security-headers.mjs"],
      exclude: ["app/layout.tsx", "lib/types.ts"],
      reporter: ["text", "lcov"],
      thresholds: { lines: 95, statements: 95, functions: 95, branches: 95 },
    },
  },
});
