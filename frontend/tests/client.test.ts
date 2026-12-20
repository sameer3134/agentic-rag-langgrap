import { describe, expect, it, vi } from "vitest";
import { errorMessage, getHealth, ingestFiles, runQuery } from "@/lib/client";

function stubFetch(res: Response) {
  const fn = vi.fn(async () => res);
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("client", () => {
  it("getHealth calls the BFF health route", async () => {
    const fn = stubFetch(Response.json({ status: "ok", phoenixUrl: "http://x" }));
    expect(await getHealth()).toEqual({ status: "ok", phoenixUrl: "http://x" });
    expect(fn.mock.calls[0]).toEqual(["/api/health", { cache: "no-store" }]);
  });

  it("ingestFiles posts multipart under the `files` key", async () => {
    const fn = stubFetch(Response.json({ ingested: ["a.pdf"], skipped: [], failed: [] }));
    const file = new File(["x"], "a.pdf");
    await ingestFiles([file], "Alice");

    const [url, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/ingest");
    expect(init.method).toBe("POST");
    expect((init.body as FormData).getAll("files")).toEqual([file]);
    expect((init.body as FormData).get("user")).toBe("Alice");
  });

  it("runQuery posts JSON", async () => {
    const fn = stubFetch(Response.json({ answer: "hi" }));
    await runQuery("what?", "Alice");

    const [url, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/query");
    expect(JSON.parse(init.body as string)).toEqual({ query: "what?", user: "Alice" });
  });

  it("throws the BFF error message", async () => {
    stubFetch(Response.json({ error: "Can't reach the backend service." }, { status: 502 }));
    await expect(runQuery("q", "Alice")).rejects.toThrow("Can't reach the backend service.");
  });

  it("falls back to status text, then to the status code", async () => {
    stubFetch(new Response("oops", { status: 500, statusText: "Server Error" }));
    await expect(runQuery("q", "Alice")).rejects.toThrow("Server Error");

    stubFetch(new Response("oops", { status: 500, statusText: "" }));
    await expect(runQuery("q", "Alice")).rejects.toThrow("Request failed (500)");

    stubFetch(Response.json({ nope: true }, { status: 500, statusText: "Bad" }));
    await expect(runQuery("q", "Alice")).rejects.toThrow("Bad");
  });

  it("errorMessage handles Error and non-Error values", () => {
    expect(errorMessage(new Error("boom"))).toBe("boom");
    expect(errorMessage("plain")).toBe("plain");
  });
});
