export interface IngestResult {
  ingested: string[];
  skipped: string[];
  failed: string[];
}

export interface GradedDocument {
  source: string;
  page: number | null;
  content: string;
  score: number | null;
  relevant: boolean;
  reason: string;
}

export interface QueryResult {
  final_answer: string;
  original_query: string;
  reformulated_query: string | null;
  iteration_count: number;
  documents: GradedDocument[];
}

export interface Health {
  status: string;
  phoenix_url: string;
}

async function parse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export async function getHealth(): Promise<Health> {
  return parse<Health>(await fetch("/api/health"));
}

export async function ingestFiles(files: File[]): Promise<IngestResult> {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  return parse<IngestResult>(await fetch("/api/ingest", { method: "POST", body: form }));
}

export async function runQuery(query: string): Promise<QueryResult> {
  return parse<QueryResult>(
    await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }),
    }),
  );
}
