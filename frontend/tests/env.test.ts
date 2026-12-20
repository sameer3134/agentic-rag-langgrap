// @vitest-environment node
import { describe, expect, it, vi } from "vitest";
import { EnvError, getEnv, resetEnvCache } from "@/lib/server/env";

function setEnv(values: Record<string, string>) {
  for (const key of ["NODE_ENV", "BACKEND_URL", "BACKEND_API_KEY", "LOG_LEVEL"]) vi.stubEnv(key, values[key] ?? "");
}

describe("getEnv", () => {
  it("applies development defaults", () => {
    setEnv({ NODE_ENV: "development" });
    expect(getEnv()).toEqual({
      nodeEnv: "development",
      isProduction: false,
      backendUrl: "http://localhost:8000",
      backendApiKey: undefined,
      logLevel: "info",
    });
  });

  it("treats blank values as unset, trims, and strips trailing slashes", () => {
    setEnv({ NODE_ENV: "  ", BACKEND_URL: "http://api.internal:9000///", BACKEND_API_KEY: "  key  ", LOG_LEVEL: "" });
    const env = getEnv();
    expect(env.nodeEnv).toBe("development");
    expect(env.backendUrl).toBe("http://api.internal:9000");
    expect(env.backendApiKey).toBe("key");
  });

  it("accepts a valid production configuration", () => {
    setEnv({ NODE_ENV: "production", BACKEND_URL: "https://api.example.com", BACKEND_API_KEY: "k".repeat(16), LOG_LEVEL: "warn" });
    expect(getEnv()).toMatchObject({ isProduction: true, logLevel: "warn", backendApiKey: "k".repeat(16) });
  });

  it("requires the API key in production", () => {
    setEnv({ NODE_ENV: "production" });
    expect(() => getEnv()).toThrow(EnvError);
    expect(() => getEnv()).toThrow(/BACKEND_API_KEY: is required in production/);
  });

  it("rejects a short API key in production but allows one in development", () => {
    setEnv({ NODE_ENV: "production", BACKEND_API_KEY: "short" });
    expect(() => getEnv()).toThrow(/at least 16 characters/);
    resetEnvCache();
    setEnv({ NODE_ENV: "development", BACKEND_API_KEY: "short" });
    expect(getEnv().backendApiKey).toBe("short");
  });

  it("rejects bad URLs, schemes and enums, listing every problem", () => {
    setEnv({ NODE_ENV: "staging", BACKEND_URL: "ftp://files", LOG_LEVEL: "loud" });
    expect(() => getEnv()).toThrow(/NODE_ENV[\s\S]*BACKEND_URL[\s\S]*LOG_LEVEL|BACKEND_URL[\s\S]*NODE_ENV/);

    resetEnvCache();
    setEnv({ NODE_ENV: "development", BACKEND_URL: "not a url" });
    expect(() => getEnv()).toThrow(/BACKEND_URL/);
  });

  it("memoises until reset", () => {
    setEnv({ NODE_ENV: "development", BACKEND_URL: "http://one:1" });
    expect(getEnv().backendUrl).toBe("http://one:1");
    setEnv({ NODE_ENV: "development", BACKEND_URL: "http://two:2" });
    expect(getEnv().backendUrl).toBe("http://one:1");
    resetEnvCache();
    expect(getEnv().backendUrl).toBe("http://two:2");
  });
});
