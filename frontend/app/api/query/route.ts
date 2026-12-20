import { BACKEND_ROUTES, LIMITS, TIMEOUTS_MS } from "@/lib/config";
import { backendFetch } from "@/lib/server/backend";
import { getRequestId, jsonError, jsonOk, toErrorResponse } from "@/lib/server/http";
import { validateUserName } from "@/lib/user";
import { toQueryView, type BackendQueryResponse } from "@/lib/server/views";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<Response> {
  const requestId = getRequestId(request);

  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return jsonError("Request body must be valid JSON.", 400, requestId);
  }

  const fields = payload as { query?: unknown; user?: unknown } | null;
  const raw = fields?.query;
  const query = typeof raw === "string" ? raw.trim() : "";
  if (!query) return jsonError("A non-empty question is required.", 400, requestId);
  if (query.length > LIMITS.maxQueryLength) {
    return jsonError(`Question must be at most ${LIMITS.maxQueryLength} characters.`, 400, requestId);
  }

  const user = validateUserName(fields?.user);
  if (!user.ok) return jsonError(user.error, 400, requestId);

  try {
    const result = await backendFetch<BackendQueryResponse>(BACKEND_ROUTES.query, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, user: user.name }),
      timeoutMs: TIMEOUTS_MS.query,
      requestId,
    });
    return jsonOk(toQueryView(result), requestId);
  } catch (err) {
    return toErrorResponse(err, requestId, "query");
  }
}
