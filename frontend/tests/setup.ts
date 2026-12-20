import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach } from "vitest";
import { resetEnvCache } from "@/lib/server/env";

// getEnv() memoises process.env; tests stub env per case, so always start fresh.
beforeEach(() => resetEnvCache());
afterEach(() => {
  cleanup();
  resetEnvCache();
});
