/**
 * Validated server environment. This is the only place that reads process.env
 * for application config. Server-only: it exposes secrets, so import it from
 * route handlers and lib/server/** only, never from components.
 */
import { z } from "zod";
import { MIN_API_KEY_LENGTH } from "../config";

export class EnvError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "EnvError";
  }
}

const blankToUndefined = (v: unknown) => (typeof v === "string" && v.trim() === "" ? undefined : v);

const schema = z
  .object({
    NODE_ENV: z.preprocess(blankToUndefined, z.enum(["development", "test", "production"]).default("development")),
    BACKEND_URL: z.preprocess(
      blankToUndefined,
      z
        .string()
        .url()
        .refine((u) => /^https?:\/\//.test(u), "must be an http(s) URL")
        .default("http://localhost:8000"),
    ),
    BACKEND_API_KEY: z.preprocess(blankToUndefined, z.string().trim().optional()),
    LOG_LEVEL: z.preprocess(blankToUndefined, z.enum(["debug", "info", "warn", "error"]).default("info")),
  })
  .superRefine((env, ctx) => {
    if (env.NODE_ENV !== "production") return;
    if (!env.BACKEND_API_KEY) {
      ctx.addIssue({ code: "custom", path: ["BACKEND_API_KEY"], message: "is required in production" });
    } else if (env.BACKEND_API_KEY.length < MIN_API_KEY_LENGTH) {
      ctx.addIssue({
        code: "custom",
        path: ["BACKEND_API_KEY"],
        message: `must be at least ${MIN_API_KEY_LENGTH} characters in production`,
      });
    }
  });

export interface Env {
  nodeEnv: "development" | "test" | "production";
  isProduction: boolean;
  /** FastAPI base URL with no trailing slash. */
  backendUrl: string;
  backendApiKey: string | undefined;
  logLevel: "debug" | "info" | "warn" | "error";
}

let cached: Env | undefined;

/** Parse and validate process.env once. Throws EnvError listing every problem. */
export function getEnv(): Env {
  if (cached) return cached;

  const parsed = schema.safeParse(process.env);
  if (!parsed.success) {
    const problems = parsed.error.issues.map((i) => `${i.path.join(".") || "env"}: ${i.message}`);
    throw new EnvError(`Invalid environment configuration:\n  - ${problems.join("\n  - ")}`);
  }

  const env = parsed.data;
  cached = {
    nodeEnv: env.NODE_ENV,
    isProduction: env.NODE_ENV === "production",
    backendUrl: env.BACKEND_URL.replace(/\/+$/, ""),
    backendApiKey: env.BACKEND_API_KEY || undefined,
    logLevel: env.LOG_LEVEL,
  };
  return cached;
}

/** Test helper: drop the memoised result so the next getEnv() re-reads process.env. */
export function resetEnvCache(): void {
  cached = undefined;
}
