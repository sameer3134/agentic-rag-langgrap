import { BACKEND_ROUTES, LIMITS, TIMEOUTS_MS } from "@/lib/config";
import { backendFetch } from "@/lib/server/backend";
import { getRequestId, jsonError, jsonOk, toErrorResponse } from "@/lib/server/http";
import type { IngestResult } from "@/lib/types";
import { validateUserName } from "@/lib/user";

export const dynamic = "force-dynamic";

const MAX_FILE_MB = LIMITS.maxFileBytes / (1024 * 1024);

function isPdf(file: File): boolean {
  return file.name.toLowerCase().endsWith(".pdf");
}

export async function POST(request: Request): Promise<Response> {
  const requestId = getRequestId(request);

  // Refuse oversized bodies before buffering them in memory.
  const declared = Number(request.headers.get("content-length") ?? 0);
  if (declared > LIMITS.maxRequestBytes) {
    return jsonError("Upload is too large.", 413, requestId);
  }

  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return jsonError("Expected a multipart/form-data upload.", 400, requestId);
  }

  const user = validateUserName(form.get("user"));
  if (!user.ok) return jsonError(user.error, 400, requestId);

  const files = form.getAll("files").filter((f): f is File => f instanceof File);
  if (files.length === 0) return jsonError("Attach at least one PDF.", 400, requestId);
  if (files.length > LIMITS.maxFiles) {
    return jsonError(`Upload at most ${LIMITS.maxFiles} files at a time.`, 400, requestId);
  }

  const rejected: string[] = [];
  const outbound = new FormData();
  outbound.append("user", user.name);
  for (const file of files) {
    if (!isPdf(file)) rejected.push(`${file.name}: not a PDF`);
    else if (file.size > LIMITS.maxFileBytes) rejected.push(`${file.name}: larger than ${MAX_FILE_MB} MB`);
    else outbound.append("files", file, file.name);
  }

  try {
    const result: IngestResult = outbound.has("files")
      ? await backendFetch<IngestResult>(BACKEND_ROUTES.ingest, {
          method: "POST",
          body: outbound,
          timeoutMs: TIMEOUTS_MS.ingest,
          requestId,
        })
      : { ingested: [], skipped: [], failed: [] };
    return jsonOk({ ...result, failed: [...result.failed, ...rejected] }, requestId);
  } catch (err) {
    return toErrorResponse(err, requestId, "ingest");
  }
}
