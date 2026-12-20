/**
 * Server-side client for the FastAPI service. Server-only: it attaches the
 * shared secret, so only route handlers under app/api/** may import it.
 */
import { API_KEY_HEADER, REQUEST_ID_HEADER } from "../config";
import { getEnv } from "./env";

export class BackendError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
    this.name = "BackendError";
  }
}

export interface BackendRequest {
  method?: "GET" | "POST";
  body?: BodyInit;
  headers?: Record<string, string>;
  timeoutMs: number;
  /** Forwarded so a request can be traced across BFF and backend logs. */
  requestId?: string;
}

export async function backendFetch<T>(path: string, req: BackendRequest): Promise<T> {
  const { backendUrl, backendApiKey } = getEnv();
  const headers: Record<string, string> = { ...req.headers };
  if (backendApiKey) headers[API_KEY_HEADER] = backendApiKey;
  if (req.requestId) headers[REQUEST_ID_HEADER] = req.requestId;

  let res: Response;
  try {
    res = await fetch(`${backendUrl}${path}`, {
      method: req.method ?? "GET",
      body: req.body,
      headers,
      signal: AbortSignal.timeout(req.timeoutMs),
      cache: "no-store",
    });
  } catch (err) {
    if (err instanceof Error && err.name === "TimeoutError") {
      throw new BackendError("The backend took too long to respond.", 504);
    }
    throw new BackendError("Can't reach the backend service.", 502);
  }

  if (!res.ok) throw new BackendError(await errorMessage(res), mapStatus(res.status));
  return (await res.json()) as T;
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") return body.detail;
    if (body?.detail !== undefined) return JSON.stringify(body.detail);
  } catch {
    /* body wasn't JSON */
  }
  return res.statusText || `Backend request failed (${res.status})`;
}

/** 4xx validation errors pass through; auth and server faults surface as 502. */
function mapStatus(status: number): number {
  return status === 422 || status === 400 ? status : 502;
}
