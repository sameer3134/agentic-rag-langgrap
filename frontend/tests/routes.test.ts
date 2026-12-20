// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as health } from "@/app/api/health/route";
import { POST as ingest } from "@/app/api/ingest/route";
import { POST as query } from "@/app/api/query/route";
import { MAX_FILES, MAX_FILE_BYTES, MAX_QUERY_LENGTH } from "@/lib/server/limits";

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

const pdf = (name = "a.pdf", size = 4) => new File([new Uint8Array(size)], name, { type: "application/pdf" });

function uploadRequest(files: File[]) {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  return new Request("http://bff/api/ingest", { method: "POST", body: form });
}

afterEach(() => vi.unstubAllEnvs());

describe("GET /api/health", () => {
  it("returns the UI view model", async () => {
    stubBackend(Response.json({ status: "ok", phoenix_url: "http://localhost:6006" }));
    const res = await health();
    expect(await res.json()).toEqual({ status: "ok", phoenixUrl: "http://localhost:6006" });
  });

  it("returns 502 when the backend is unreachable", async () => {
    stubBackend(() => {
      throw new TypeError("fetch failed");
    });
    const res = await health();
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
    const res = await query(jsonRequest({ query: "  what?  " }));
    const body = await res.json();

    const [, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string)).toEqual({ query: "what?" });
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

  it("rejects over-long questions", async () => {
    const fetchFn = stubBackend(Response.json({}));
    const res = await query(jsonRequest({ query: "x".repeat(MAX_QUERY_LENGTH + 1) }));
    expect(res.status).toBe(400);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("surfaces backend failures without leaking internals", async () => {
    stubBackend(Response.json({ detail: "openai down" }, { status: 500 }));
    const res = await query(jsonRequest({ query: "q" }));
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
  });

  it("rejects non-PDFs and oversize files locally, forwarding only valid ones", async () => {
    const fetchFn = stubBackend(Response.json({ ingested: ["ok.pdf"], skipped: [], failed: ["x.pdf: bad"] }));
    const res = await ingest(
      uploadRequest([pdf("ok.pdf"), new File(["hi"], "notes.txt"), pdf("big.PDF", MAX_FILE_BYTES + 1)]),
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
    expect((await ingest(uploadRequest(Array.from({ length: MAX_FILES + 1 }, () => pdf())))).status).toBe(400);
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
