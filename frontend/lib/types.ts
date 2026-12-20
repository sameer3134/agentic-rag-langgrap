/** View models: the contract between the BFF (server) and the browser. */

export interface IngestResult {
  ingested: string[];
  skipped: string[];
  failed: string[];
}

export interface Chunk {
  id: string;
  source: string;
  /** 1-based page label, e.g. "p.3"; null when the page is unknown. */
  pageLabel: string | null;
  score: number | null;
  /** True when the grader accepted this chunk (score >= PASS_THRESHOLD). */
  passed: boolean;
  reason: string;
  content: string;
}

export interface QueryView {
  answer: string;
  originalQuery: string;
  reformulatedQuery: string | null;
  iterations: number;
  chunks: Chunk[];
}

export interface HealthView {
  status: string;
  phoenixUrl: string;
}

export interface ApiErrorBody {
  error: string;
}
