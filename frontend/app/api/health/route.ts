import { BACKEND_ROUTES, TIMEOUTS_MS } from "@/lib/config";
import { backendFetch } from "@/lib/server/backend";
import { getRequestId, jsonOk, toErrorResponse } from "@/lib/server/http";
import { toHealthView, type BackendHealth } from "@/lib/server/views";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<Response> {
  const requestId = getRequestId(request);
  try {
    const health = await backendFetch<BackendHealth>(BACKEND_ROUTES.health, {
      timeoutMs: TIMEOUTS_MS.health,
      requestId,
    });
    return jsonOk(toHealthView(health), requestId);
  } catch (err) {
    return toErrorResponse(err, requestId, "health");
  }
}
