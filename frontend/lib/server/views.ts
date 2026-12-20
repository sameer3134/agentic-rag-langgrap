import type { Chunk, HealthView, QueryView } from "../types";

/** Mirrors GRADE_THRESHOLD in the backend (graph/nodes.py). */
export const PASS_THRESHOLD = 0.7;

/** Raw shapes returned by the FastAPI service. */
export interface BackendDocument {
  source: string;
  page: number | null;
  content: string;
  score: number | null;
  relevant: boolean;
  reason: string;
}

export interface BackendQueryResponse {
  final_answer: string;
  original_query: string;
  reformulated_query: string | null;
  iteration_count: number;
  documents: BackendDocument[];
}

export interface BackendHealth {
  status: string;
  phoenix_url: string;
}

export function toChunk(doc: BackendDocument, index: number): Chunk {
  return {
    id: `${doc.source}-${doc.page ?? "x"}-${index}`,
    source: doc.source,
    pageLabel: doc.page === null ? null : `p.${doc.page + 1}`,
    score: doc.score,
    passed: doc.relevant && (doc.score ?? 0) >= PASS_THRESHOLD,
    reason: doc.reason,
    content: doc.content,
  };
}

export function toQueryView(res: BackendQueryResponse): QueryView {
  return {
    answer: res.final_answer,
    originalQuery: res.original_query,
    reformulatedQuery: res.reformulated_query,
    iterations: res.iteration_count,
    chunks: res.documents.map(toChunk),
  };
}

export function toHealthView(res: BackendHealth): HealthView {
  return { status: res.status, phoenixUrl: res.phoenix_url };
}
