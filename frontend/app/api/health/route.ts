import { backendFetch } from "@/lib/server/backend";
import { toErrorResponse } from "@/lib/server/http";
import { toHealthView, type BackendHealth } from "@/lib/server/views";

export const dynamic = "force-dynamic";

export async function GET(): Promise<Response> {
  try {
    const health = await backendFetch<BackendHealth>("/api/health", { timeoutMs: 5_000 });
    return Response.json(toHealthView(health));
  } catch (err) {
    return toErrorResponse(err);
  }
}
