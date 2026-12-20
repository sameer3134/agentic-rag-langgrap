import { getEnv } from "./env";

/**
 * Validate the environment at server start. In production an invalid
 * configuration terminates the process (so the orchestrator restarts or alerts)
 * instead of serving 500s; in development it throws so the overlay shows why.
 * `exit` is injectable for tests.
 */
export function validateEnvOrExit(exit: (code: number) => never = process.exit): void {
  try {
    getEnv();
  } catch (err) {
    if (process.env.NODE_ENV !== "production") throw err;
    console.error(
      JSON.stringify({
        time: new Date().toISOString(),
        level: "error",
        message: "invalid configuration, refusing to start",
        error: err instanceof Error ? err.message : String(err),
      }),
    );
    exit(1);
  }
}
