import { backendFetch } from "@/lib/server/backend";
import { jsonError, toErrorResponse } from "@/lib/server/http";
import { MAX_FILE_BYTES, MAX_FILES } from "@/lib/server/limits";
import type { IngestResult } from "@/lib/types";

export const dynamic = "force-dynamic";

function isPdf(file: File): boolean {
  return file.name.toLowerCase().endsWith(".pdf");
}

export async function POST(request: Request): Promise<Response> {
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return jsonError("Expected a multipart/form-data upload.", 400);
  }

  const files = form.getAll("files").filter((f): f is File => f instanceof File);
  if (files.length === 0) return jsonError("Attach at least one PDF.", 400);
  if (files.length > MAX_FILES) return jsonError(`Upload at most ${MAX_FILES} files at a time.`, 400);

  const rejected: string[] = [];
  const outbound = new FormData();
  for (const file of files) {
    if (!isPdf(file)) rejected.push(`${file.name}: not a PDF`);
    else if (file.size > MAX_FILE_BYTES) rejected.push(`${file.name}: larger than 25 MB`);
    else outbound.append("files", file, file.name);
  }

  try {
    const result: IngestResult = outbound.has("files")
      ? await backendFetch<IngestResult>("/api/ingest", {
          method: "POST",
          body: outbound,
          timeoutMs: 300_000,
        })
      : { ingested: [], skipped: [], failed: [] };
    return Response.json({ ...result, failed: [...result.failed, ...rejected] });
  } catch (err) {
    return toErrorResponse(err);
  }
}
