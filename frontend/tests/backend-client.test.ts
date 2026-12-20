// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";
import { BackendError, backendFetch } from "@/lib/server/backend";
import { getRequestId, jsonError, jsonOk, toErrorResponse } from "@/lib/server/http";
import { EnvError } from "@/lib/server/env";

function mockFetch(impl: (url: string, init: RequestInit) => Promise<Response> | Response) {
  const fn = vi.fn(async (url: string, init: RequestInit) => impl(url, init));
  vi.stubGlobal("fetch", fn);
  return fn;
}


describe("backendFetch", () => {
  it("calls the default backend URL and parses JSON", async () => {
    const fetchFn = mockFetch(() => Response.json({ ok: 1 }));
    const out = await backendFetch<{ ok: number }>("/api/health", { timeoutMs: 1000 });

    expect(out).toEqual({ ok: 1 });
    expect(fetchFn.mock.calls[0][0]).toBe("http://localhost:8000/api/health");
    expect(fetchFn.mock.calls[0][1].method).toBe("GET");
  });

  it("uses BACKEND_URL (trailing slash trimmed) and sends the API key", async () => {
    vi.stubEnv("BACKEND_URL", "http://api.internal:9000/");
    vi.stubEnv("BACKEND_API_KEY", "s3cret");
    const fetchFn = mockFetch(() => Response.json({}));

    await backendFetch("/api/query", {
      method: "POST",
      body: "{}",
      headers: { "Content-Type": "application/json" },
      timeoutMs: 1000,
    });

    const [url, init] = fetchFn.mock.calls[0];
    expect(url).toBe("http://api.internal:9000/api/query");
    expect(init.method).toBe("POST");
    expect(init.headers).toEqual({ "Content-Type": "application/json", "X-API-Key": "s3cret" });
  });

  it("forwards the request id", async () => {
    const fetchFn = mockFetch(() => Response.json({}));
    await backendFetch("/x", { timeoutMs: 1000, requestId: "req-1" });
    expect(fetchFn.mock.calls[0][1].headers).toEqual({ "X-Request-ID": "req-1" });
  });

  it("omits the API key header when none is configured", async () => {
    vi.stubEnv("BACKEND_API_KEY", "");
    const fetchFn = mockFetch(() => Response.json({}));
    await backendFetch("/x", { timeoutMs: 1000 });
    expect(fetchFn.mock.calls[0][1].headers).toEqual({});
  });

  it("maps network failures to 502", async () => {
    mockFetch(() => {
      throw new TypeError("fetch failed");
    });
    await expect(backendFetch("/x", { timeoutMs: 1000 })).rejects.toMatchObject({
      status: 502,
      message: "Can't reach the backend service.",
    });
  });

  it("maps timeouts to 504", async () => {
    mockFetch(() => {
      throw new DOMException("timed out", "TimeoutError");
    });
    await expect(backendFetch("/x", { timeoutMs: 1 })).rejects.toMatchObject({ status: 504 });
  });

  it("passes 422 and 400 through with the string detail", async () => {
    mockFetch(() => Response.json({ detail: "query must not be blank" }, { status: 422 }));
    await expect(backendFetch("/x", { timeoutMs: 1000 })).rejects.toMatchObject({
      status: 422,
      message: "query must not be blank",
    });

    mockFetch(() => Response.json({ detail: "bad" }, { status: 400 }));
    await expect(backendFetch("/x", { timeoutMs: 1000 })).rejects.toMatchObject({ status: 400 });
  });

  it("stringifies structured detail", async () => {
    mockFetch(() => Response.json({ detail: [{ msg: "x" }] }, { status: 422 }));
    await expect(backendFetch("/x", { timeoutMs: 1000 })).rejects.toMatchObject({
      message: JSON.stringify([{ msg: "x" }]),
    });
  });

  it("surfaces backend 401 and 500 as 502", async () => {
    mockFetch(() => Response.json({ detail: "invalid or missing API key" }, { status: 401 }));
    await expect(backendFetch("/x", { timeoutMs: 1000 })).rejects.toMatchObject({ status: 502 });

    mockFetch(() => Response.json({ detail: "boom" }, { status: 500 }));
    await expect(backendFetch("/x", { timeoutMs: 1000 })).rejects.toMatchObject({
      status: 502,
      message: "boom",
    });
  });

  it("falls back to the status text for non-JSON or detail-less errors", async () => {
    mockFetch(() => new Response("<html>", { status: 503, statusText: "Service Unavailable" }));
    await expect(backendFetch("/x", { timeoutMs: 1000 })).rejects.toMatchObject({
      message: "Service Unavailable",
    });

    mockFetch(() => Response.json({}, { status: 500, statusText: "" }));
    await expect(backendFetch("/x", { timeoutMs: 1000 })).rejects.toMatchObject({
      message: "Backend request failed (500)",
    });
  });
});

describe("http helpers", () => {
  const json = (res: Response) => res.json();

  it("getRequestId reuses a well-formed id and mints one otherwise", () => {
    const req = (id?: string) => new Request("http://x", { headers: id ? { "X-Request-ID": id } : {} });
    expect(getRequestId(req("abc-123"))).toBe("abc-123");
    expect(getRequestId(req())).toMatch(/^[0-9a-f-]{36}$/);
    expect(getRequestId(req("bad id!"))).toMatch(/^[0-9a-f-]{36}$/);
    expect(getRequestId(req("x".repeat(65)))).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("jsonOk and jsonError are uncacheable and carry the request id", async () => {
    const ok = jsonOk({ a: 1 }, "r1");
    expect(ok.headers.get("Cache-Control")).toBe("no-store");
    expect(ok.headers.get("X-Request-ID")).toBe("r1");
    expect(await json(ok)).toEqual({ a: 1 });

    const err = jsonError("nope", 418, "r2");
    expect(err.status).toBe(418);
    expect(err.headers.get("X-Request-ID")).toBe("r2");
    expect(await json(err)).toEqual({ error: "nope" });
  });

  it("toErrorResponse maps BackendError and logs by severity", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    const down = toErrorResponse(new BackendError("down", 502), "r3", "query");
    expect(down.status).toBe(502);
    expect(await json(down)).toEqual({ error: "down" });
    expect(JSON.parse(error.mock.calls[0][0])).toMatchObject({ requestId: "r3", route: "query", status: 502 });

    const bad = toErrorResponse(new BackendError("blank", 422), "r4", "query");
    expect(bad.status).toBe(422);
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("toErrorResponse never leaks unknown or config error details to clients", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});

    const unknown = toErrorResponse(new Error("sk-secret internals"), "r5", "ingest");
    expect(unknown.status).toBe(500);
    expect(await json(unknown)).toEqual({ error: "Unexpected server error." });

    const config = toErrorResponse(new EnvError("BACKEND_API_KEY: is required"), "r6", "health");
    expect(await json(config)).toEqual({ error: "Unexpected server error." });

    const nonError = toErrorResponse("just a string", "r7", "health");
    expect(nonError.status).toBe(500);

    const logged = error.mock.calls.map((c) => JSON.parse(c[0]));
    expect(logged[0]).toMatchObject({ kind: "unknown", error: "sk-secret internals" });
    expect(logged[1]).toMatchObject({ kind: "config" });
    expect(logged[2]).toMatchObject({ error: "just a string" });
  });
});
