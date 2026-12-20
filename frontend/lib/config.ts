/**
 * Static application configuration: product limits, timeouts and route names.
 * Safe to import from both server and browser code. It contains no secrets and
 * never reads the environment (see lib/server/env.ts for that).
 *
 * LIMITS and PASS_THRESHOLD mirror backend/config.py; change both together.
 */

export const LIMITS = {
  maxQueryLength: 2_000,
  maxUserNameLength: 64,
  maxFiles: 20,
  maxFileBytes: 25 * 1024 * 1024,
  /** Whole-request cap, checked from Content-Length before the body is buffered. */
  maxRequestBytes: 100 * 1024 * 1024,
} as const;

export const TIMEOUTS_MS = {
  health: 5_000,
  query: 120_000,
  ingest: 300_000,
} as const;

/** A chunk "passed" grading iff its score is at least this (backend GRADE_THRESHOLD). */
export const PASS_THRESHOLD = 0.7;

/** Routes the browser calls (served by this app's BFF handlers). */
export const BFF_ROUTES = {
  health: "/api/health",
  ingest: "/api/ingest",
  query: "/api/query",
} as const;

/** Routes the BFF calls on the FastAPI service. */
export const BACKEND_ROUTES = {
  health: "/api/health",
  ingest: "/api/ingest",
  query: "/api/query",
} as const;

/** Browser storage key for the current workspace name. */
export const USER_STORAGE_KEY = "crag.user";

export const REQUEST_ID_HEADER = "X-Request-ID";
export const API_KEY_HEADER = "X-API-Key";

export const MIN_API_KEY_LENGTH = 16;
