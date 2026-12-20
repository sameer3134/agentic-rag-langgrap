// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";
import { BackendError, backendFetch } from "@/lib/server/backend";
import { jsonError, toErrorResponse } from "@/lib/server/http";

function mockFetch(impl: (url: string, init: RequestInit) => Promise<Response> | Response) {
  const fn = vi.fn(async (url: string, init: RequestInit) => impl(url, init));
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => vi.unstubAllEnvs());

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
  it("jsonError builds a JSON error response", async () => {
    const res = jsonError("nope", 418);
    expect(res.status).toBe(418);
    expect(await res.json()).toEqual({ error: "nope" });
  });

  it("toErrorResponse maps BackendError and unknown errors", async () => {
    const known = toErrorResponse(new BackendError("down", 502));
    expect(known.status).toBe(502);
    expect(await known.json()).toEqual({ error: "down" });

    const unknown = toErrorResponse(new Error("secret internals"));
    expect(unknown.status).toBe(500);
    expect(await unknown.json()).toEqual({ error: "Unexpected server error." });
  });
});
