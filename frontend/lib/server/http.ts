import { REQUEST_ID_HEADER } from "../config";
import { BackendError } from "./backend";
import { EnvError } from "./env";
import { logger } from "./logger";

/** Use the caller's request id when it is well-formed, otherwise mint one. */
export function getRequestId(request: Request): string {
  const incoming = request.headers.get(REQUEST_ID_HEADER) ?? "";
  return /^[A-Za-z0-9._-]{1,64}$/.test(incoming) ? incoming : crypto.randomUUID();
}

function headersFor(requestId: string): HeadersInit {
  return { "Cache-Control": "no-store", [REQUEST_ID_HEADER]: requestId };
}

export function jsonOk(body: unknown, requestId: string): Response {
  return Response.json(body, { headers: headersFor(requestId) });
}

export function jsonError(message: string, status: number, requestId: string): Response {
  return Response.json({ error: message }, { status, headers: headersFor(requestId) });
}

/** Convert anything thrown inside a route handler into a safe JSON error response. */
export function toErrorResponse(err: unknown, requestId: string, route: string): Response {
  if (err instanceof BackendError) {
    logger[err.status >= 500 ? "error" : "warn"]("backend request failed", {
      requestId,
      route,
      status: err.status,
      error: err.message,
    });
    return jsonError(err.message, err.status, requestId);
  }
  // Includes EnvError: the message is for operators (logs), never for clients.
  logger.error("unexpected error", {
    requestId,
    route,
    kind: err instanceof EnvError ? "config" : "unknown",
    error: err instanceof Error ? err.message : String(err),
  });
  return jsonError("Unexpected server error.", 500, requestId);
}
