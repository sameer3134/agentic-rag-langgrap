// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(console, "warn").mockImplementation(() => {});
});
import { GET as health } from "@/app/api/health/route";
import { POST as ingest } from "@/app/api/ingest/route";
import { POST as query } from "@/app/api/query/route";
import { LIMITS } from "@/lib/config";

function stubBackend(response: Response | (() => never)) {
  const fn = vi.fn(async () => {
    if (typeof response === "function") return response();
    return response;
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

const jsonRequest = (body: unknown, raw = false) =>
  new Request("http://bff/api/query", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: raw ? (body as string) : JSON.stringify(body),
  });

const asUser = (body: Record<string, unknown>) => ({ user: "Alice B", ...body });

const pdf = (name = "a.pdf", size = 4) => new File([new Uint8Array(size)], name, { type: "application/pdf" });

function uploadRequest(files: File[], user: string | null = "Alice B") {
  const form = new FormData();
  if (user !== null) form.append("user", user);
  files.forEach((f) => form.append("files", f));
  return new Request("http://bff/api/ingest", { method: "POST", body: form });
}


describe("GET /api/health", () => {
  it("returns the UI view model", async () => {
    stubBackend(Response.json({ status: "ok", phoenix_url: "http://localhost:6006" }));
    const res = await health(new Request("http://bff/api/health"));
    expect(await res.json()).toEqual({ status: "ok", phoenixUrl: "http://localhost:6006" });
  });

  it("returns 502 when the backend is unreachable", async () => {
    stubBackend(() => {
      throw new TypeError("fetch failed");
    });
    const res = await health(new Request("http://bff/api/health"));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ error: "Can't reach the backend service." });
  });
});

describe("POST /api/query", () => {
  const backendBody = {
    final_answer: "42",
    original_query: "what?",
    reformulated_query: null,
    iteration_count: 0,
    documents: [{ source: "a.pdf", page: 0, content: "c", score: 0.8, relevant: true, reason: "ok" }],
  };

  it("validates, forwards the trimmed query and returns the view model", async () => {
    const fetchFn = stubBackend(Response.json(backendBody));
    const res = await query(jsonRequest(asUser({ query: "  what?  " })));
    const body = await res.json();

    const [, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string)).toEqual({ query: "what?", user: "Alice B" });
    expect(body.answer).toBe("42");
    expect(body.chunks[0]).toMatchObject({ pageLabel: "p.1", passed: true });
  });

  it.each([
    ["not JSON", "{oops", true],
    ["missing query", {}, false],
    ["blank query", { query: "   " }, false],
    ["non-string query", { query: 5 }, false],
    ["null body", null, false],
  ])("rejects %s with 400 and never calls the backend", async (_name, body, raw) => {
    const fetchFn = stubBackend(Response.json({}));
    const res = await query(jsonRequest(body, raw as boolean));
    expect(res.status).toBe(400);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it.each([
    ["missing", undefined],
    ["blank", "   "],
    ["no letters or digits", "!!!"],
    ["too long", "x".repeat(LIMITS.maxUserNameLength + 1)],
    ["not a string", 7],
  ])("rejects a %s workspace name with 400", async (_name, user) => {
    const fetchFn = stubBackend(Response.json({}));
    const res = await query(jsonRequest({ query: "q", user }));
    expect(res.status).toBe(400);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("rejects over-long questions", async () => {
    const fetchFn = stubBackend(Response.json({}));
    const res = await query(jsonRequest(asUser({ query: "x".repeat(LIMITS.maxQueryLength + 1) })));
    expect(res.status).toBe(400);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("surfaces backend failures without leaking internals", async () => {
    stubBackend(Response.json({ detail: "openai down" }, { status: 500 }));
    const res = await query(jsonRequest(asUser({ query: "q" })));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ error: "openai down" });
  });
});

describe("POST /api/ingest", () => {
  it("forwards PDFs and returns the backend result", async () => {
    const fetchFn = stubBackend(Response.json({ ingested: ["a.pdf"], skipped: ["b.pdf"], failed: [] }));
    const res = await ingest(uploadRequest([pdf("a.pdf"), pdf("b.pdf")]));

    expect(await res.json()).toEqual({ ingested: ["a.pdf"], skipped: ["b.pdf"], failed: [] });
    const [, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.body as FormData).getAll("files")).toHaveLength(2);
    expect((init.body as FormData).get("user")).toBe("Alice B");
  });

  it("requires a valid workspace name and never reaches the backend without one", async () => {
    const fetchFn = stubBackend(Response.json({}));
    expect((await ingest(uploadRequest([pdf()], null))).status).toBe(400);
    expect((await ingest(uploadRequest([pdf()], "!!!"))).status).toBe(400);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("rejects non-PDFs and oversize files locally, forwarding only valid ones", async () => {
    const fetchFn = stubBackend(Response.json({ ingested: ["ok.pdf"], skipped: [], failed: ["x.pdf: bad"] }));
    const res = await ingest(
      uploadRequest([pdf("ok.pdf"), new File(["hi"], "notes.txt"), pdf("big.PDF", LIMITS.maxFileBytes + 1)]),
    );

    expect(await res.json()).toEqual({
      ingested: ["ok.pdf"],
      skipped: [],
      failed: ["x.pdf: bad", "notes.txt: not a PDF", "big.PDF: larger than 25 MB"],
    });
    const [, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.body as FormData).getAll("files")).toHaveLength(1);
  });

  it("skips the backend entirely when nothing valid remains", async () => {
    const fetchFn = stubBackend(Response.json({}));
    const res = await ingest(uploadRequest([new File(["hi"], "notes.txt")]));

    expect(await res.json()).toEqual({ ingested: [], skipped: [], failed: ["notes.txt: not a PDF"] });
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("400s when no files, too many files, or not multipart", async () => {
    const fetchFn = stubBackend(Response.json({}));
    expect((await ingest(uploadRequest([]))).status).toBe(400);
    expect((await ingest(uploadRequest(Array.from({ length: LIMITS.maxFiles + 1 }, () => pdf())))).status).toBe(400);
    expect(
      (await ingest(new Request("http://bff/api/ingest", { method: "POST", body: "plain" }))).status,
    ).toBe(400);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("maps backend outages to 502", async () => {
    stubBackend(() => {
      throw new TypeError("fetch failed");
    });
    const res = await ingest(uploadRequest([pdf()]));
    expect(res.status).toBe(502);
  });
});

describe("BFF cross-cutting behaviour", () => {
  it("echoes a valid X-Request-ID, forwards it to the backend, and marks responses no-store", async () => {
    const fetchFn = stubBackend(Response.json({ status: "ok", phoenix_url: "http://x" }));
    const res = await health(new Request("http://bff/api/health", { headers: { "X-Request-ID": "trace-1" } }));

    expect(res.headers.get("X-Request-ID")).toBe("trace-1");
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    const [, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.headers as Record<string, string>)["X-Request-ID"]).toBe("trace-1");
  });

  it("refuses oversized uploads from Content-Length before reading the body", async () => {
    const fetchFn = stubBackend(Response.json({}));
    const req = new Request("http://bff/api/ingest", {
      method: "POST",
      headers: { "content-length": String(LIMITS.maxRequestBytes + 1) },
      body: "x",
    });
    const res = await ingest(req);

    expect(res.status).toBe(413);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("turns a misconfigured environment into a generic 500 (details only in logs)", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("BACKEND_API_KEY", "");
    stubBackend(Response.json({}));
    const res = await query(jsonRequest(asUser({ query: "q" })));

    expect(res.status).toBe(500);
    expect(await res.json()).toEqual({ error: "Unexpected server error." });
  });

  it("sends the API key from the server environment, never from the client", async () => {
    vi.stubEnv("BACKEND_API_KEY", "server-side-secret-123");
    const fetchFn = stubBackend(Response.json({ status: "ok", phoenix_url: "http://x" }));
    await health(new Request("http://bff/api/health", { headers: { "X-API-Key": "attacker" } }));

    const [, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.headers as Record<string, string>)["X-API-Key"]).toBe("server-side-secret-123");
  });
});
