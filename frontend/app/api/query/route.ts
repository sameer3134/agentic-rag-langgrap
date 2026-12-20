import { backendFetch } from "@/lib/server/backend";
import { jsonError, toErrorResponse } from "@/lib/server/http";
import { MAX_QUERY_LENGTH } from "@/lib/server/limits";
import { toQueryView, type BackendQueryResponse } from "@/lib/server/views";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<Response> {
  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return jsonError("Request body must be valid JSON.", 400);
  }

  const raw = (payload as { query?: unknown } | null)?.query;
  const query = typeof raw === "string" ? raw.trim() : "";
  if (!query) return jsonError("A non-empty question is required.", 400);
  if (query.length > MAX_QUERY_LENGTH) {
    return jsonError(`Question must be at most ${MAX_QUERY_LENGTH} characters.`, 400);
  }

  try {
    const result = await backendFetch<BackendQueryResponse>("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }),
      timeoutMs: 120_000,
    });
    return Response.json(toQueryView(result));
  } catch (err) {
    return toErrorResponse(err);
  }
}
