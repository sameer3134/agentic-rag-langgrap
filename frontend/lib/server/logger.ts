import { getEnv } from "./env";

type Level = "debug" | "info" | "warn" | "error";
const ORDER: Record<Level, number> = { debug: 10, info: 20, warn: 30, error: 40 };

/** The logger must work even when the environment is invalid (that is when it matters most). */
function threshold(): Level {
  try {
    return getEnv().logLevel;
  } catch {
    return "info";
  }
}

function write(level: Level, message: string, fields: Record<string, unknown>): void {
  if (ORDER[level] < ORDER[threshold()]) return;
  const line = JSON.stringify({ time: new Date().toISOString(), level, message, ...fields });
  (level === "error" ? console.error : level === "warn" ? console.warn : console.log)(line);
}

/** Structured JSON logs (one line each) for log aggregators. Never log secrets or request bodies. */
export const logger = {
  debug: (message: string, fields: Record<string, unknown> = {}) => write("debug", message, fields),
  info: (message: string, fields: Record<string, unknown> = {}) => write("info", message, fields),
  warn: (message: string, fields: Record<string, unknown> = {}) => write("warn", message, fields),
  error: (message: string, fields: Record<string, unknown> = {}) => write("error", message, fields),
};
