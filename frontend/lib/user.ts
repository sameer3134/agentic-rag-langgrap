import { LIMITS } from "./config";

/**
 * Workspace names. Documents are isolated per name (backend: crag_{slug}), so a
 * name must contain at least one ASCII letter or digit. Mirrors backend/workspace.py.
 * Isolation is by namespace, not authentication.
 */
export function validateUserName(raw: unknown): { ok: true; name: string } | { ok: false; error: string } {
  const name = typeof raw === "string" ? raw.trim() : "";
  if (!name) return { ok: false, error: "Enter a name for your workspace." };
  if (name.length > LIMITS.maxUserNameLength) {
    return { ok: false, error: `Name must be at most ${LIMITS.maxUserNameLength} characters.` };
  }
  if (!/[a-z0-9]/i.test(name)) {
    return { ok: false, error: "Name must contain at least one letter or digit (a-z, 0-9)." };
  }
  return { ok: true, name };
}
