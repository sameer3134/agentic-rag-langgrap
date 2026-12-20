/** Runs once when the Next.js server starts: a bad environment stops the boot, not the first request. */
export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    // Dynamic import keeps Node-only code (process.exit) out of the edge bundle.
    const { validateEnvOrExit } = await import("./lib/server/boot");
    validateEnvOrExit();
  }
}
