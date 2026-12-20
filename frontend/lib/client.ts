/** Browser-side client. Talks only to this app's own BFF routes under /api. */
import { BFF_ROUTES } from "./config";
import type { HealthView, IngestResult, QueryView } from "./types";

async function parse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let message = res.statusText;
    try {
      const body = await res.json();
      if (typeof body?.error === "string") message = body.error;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(message || `Request failed (${res.status})`);
  }
  return (await res.json()) as T;
}

export async function getHealth(): Promise<HealthView> {
  return parse<HealthView>(await fetch(BFF_ROUTES.health, { cache: "no-store" }));
}

export async function ingestFiles(files: File[], user: string): Promise<IngestResult> {
  const form = new FormData();
  form.append("user", user);
  files.forEach((f) => form.append("files", f));
  return parse<IngestResult>(await fetch(BFF_ROUTES.ingest, { method: "POST", body: form }));
}

export async function runQuery(query: string, user: string): Promise<QueryView> {
  return parse<QueryView>(
    await fetch(BFF_ROUTES.query, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, user }),
    }),
  );
}

export function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}
