import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import ErrorBoundary from "@/app/error";
import { BACKEND_ROUTES, BFF_ROUTES, LIMITS, PASS_THRESHOLD, TIMEOUTS_MS } from "@/lib/config";
import { register } from "@/instrumentation";
import { validateEnvOrExit } from "@/lib/server/boot";
import { resetEnvCache } from "@/lib/server/env";
import { buildSecurityHeaders } from "@/security-headers.mjs";

describe("error boundary", () => {
  it("announces the error with its digest and lets the user retry", async () => {
    const reset = vi.fn();
    const err = Object.assign(new Error("boom"), { digest: "abc123" });
    render(<ErrorBoundary error={err} reset={reset} />);

    expect(screen.getByRole("alert")).toHaveTextContent("ref abc123");
    expect(screen.getByRole("alert")).not.toHaveTextContent("boom");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(reset).toHaveBeenCalledTimes(1);
  });

  it("omits the reference when there is no digest", () => {
    render(<ErrorBoundary error={new Error("x")} reset={() => {}} />);
    expect(screen.getByRole("alert")).not.toHaveTextContent("ref");
  });
});

describe("security headers", () => {
  const byKey = (headers: { key: string; value: string }[]) => Object.fromEntries(headers.map((h) => [h.key, h.value]));

  it("locks the browser to this origin and forbids framing", () => {
    const h = byKey(buildSecurityHeaders());
    expect(h["Content-Security-Policy"]).toContain("connect-src 'self'");
    expect(h["Content-Security-Policy"]).toContain("frame-ancestors 'none'");
    expect(h["Content-Security-Policy"]).toContain("object-src 'none'");
    expect(h["Content-Security-Policy"]).not.toContain("unsafe-eval");
    expect(h["X-Frame-Options"]).toBe("DENY");
    expect(h["X-Content-Type-Options"]).toBe("nosniff");
    expect(h["Referrer-Policy"]).toBe("strict-origin-when-cross-origin");
    expect(h["Strict-Transport-Security"]).toContain("max-age=");
    expect(h["Permissions-Policy"]).toContain("camera=()");
  });

  it("allows unsafe-eval only in development", () => {
    expect(byKey(buildSecurityHeaders({ isDev: true }))["Content-Security-Policy"]).toContain("'unsafe-eval'");
    expect(byKey(buildSecurityHeaders({ isDev: false }))["Content-Security-Policy"]).not.toContain("'unsafe-eval'");
  });
});

describe("static config", () => {
  it("matches the backend contract", () => {
    expect(PASS_THRESHOLD).toBe(0.7);
    expect(LIMITS).toEqual({
      maxQueryLength: 2_000,
      maxUserNameLength: 64,
      maxFiles: 20,
      maxFileBytes: 25 * 1024 * 1024,
      maxRequestBytes: 100 * 1024 * 1024,
    });
    expect(LIMITS.maxRequestBytes).toBeGreaterThanOrEqual(LIMITS.maxFileBytes);
    expect(TIMEOUTS_MS.query).toBeGreaterThan(TIMEOUTS_MS.health);
    expect(BFF_ROUTES).toEqual(BACKEND_ROUTES);
  });
});

describe("boot validation", () => {
  it("exits with code 1 in production when the environment is invalid", () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("BACKEND_API_KEY", "");
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const exit = vi.fn() as unknown as (code: number) => never;

    validateEnvOrExit(exit);

    expect(exit).toHaveBeenCalledWith(1);
    expect(JSON.parse(error.mock.calls[0][0])).toMatchObject({ level: "error", message: expect.stringContaining("refusing to start") });
    expect(error.mock.calls[0][0]).toContain("BACKEND_API_KEY");
  });

  it("stringifies non-Error failures", async () => {
    vi.stubEnv("NODE_ENV", "production");
    const env = await import("@/lib/server/env");
    vi.spyOn(env, "getEnv").mockImplementation(() => {
      throw "plain failure";
    });
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    validateEnvOrExit(vi.fn() as unknown as (code: number) => never);
    expect(error.mock.calls[0][0]).toContain("plain failure");
  });

  it("throws instead of exiting outside production", () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("BACKEND_URL", "not a url");
    const exit = vi.fn() as unknown as (code: number) => never;

    expect(() => validateEnvOrExit(exit)).toThrow(/BACKEND_URL/);
    expect(exit).not.toHaveBeenCalled();
  });

  it("does nothing when the environment is valid", () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("BACKEND_API_KEY", "k".repeat(16));
    const exit = vi.fn() as unknown as (code: number) => never;
    validateEnvOrExit(exit);
    expect(exit).not.toHaveBeenCalled();
  });
});

describe("instrumentation", () => {
  it("validates the environment at boot in the node runtime", async () => {
    vi.stubEnv("NEXT_RUNTIME", "nodejs");
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("BACKEND_URL", "not a url");
    await expect(register()).rejects.toThrow(/BACKEND_URL/);

    vi.stubEnv("BACKEND_URL", "http://localhost:8000");
    resetEnvCache();
    await expect(register()).resolves.toBeUndefined();
  });

  it("does nothing outside the node runtime", async () => {
    vi.stubEnv("NEXT_RUNTIME", "edge");
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("BACKEND_URL", "not a url");
    await expect(register()).resolves.toBeUndefined();
  });
});
