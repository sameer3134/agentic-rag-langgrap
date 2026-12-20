import { BackendError } from "./backend";

export function jsonError(message: string, status: number): Response {
  return Response.json({ error: message }, { status });
}

/** Convert anything thrown inside a route handler into a JSON error response. */
export function toErrorResponse(err: unknown): Response {
  if (err instanceof BackendError) return jsonError(err.message, err.status);
  return jsonError("Unexpected server error.", 500);
}
