import { describe, expect, it } from "vitest";
import { PASS_THRESHOLD } from "@/lib/config";
import { toChunk, toHealthView, toQueryView } from "@/lib/server/views";

const doc = { source: "a.pdf", page: 2, content: "text", score: 0.9, relevant: true, reason: "r" };

describe("toChunk", () => {
  it("converts 0-based pages to 1-based labels and marks passing chunks", () => {
    expect(toChunk(doc, 0)).toEqual({
      id: "a.pdf-2-0",
      source: "a.pdf",
      pageLabel: "p.3",
      score: 0.9,
      passed: true,
      reason: "r",
      content: "text",
    });
  });

  it("handles page 0 and unknown pages", () => {
    expect(toChunk({ ...doc, page: 0 }, 1).pageLabel).toBe("p.1");
    const unknown = toChunk({ ...doc, page: null }, 1);
    expect(unknown.pageLabel).toBeNull();
    expect(unknown.id).toBe("a.pdf-x-1");
  });

  it("requires both the relevant flag and the threshold", () => {
    expect(toChunk({ ...doc, score: PASS_THRESHOLD }, 0).passed).toBe(true);
    expect(toChunk({ ...doc, score: 0.69 }, 0).passed).toBe(false);
    expect(toChunk({ ...doc, relevant: false }, 0).passed).toBe(false);
    expect(toChunk({ ...doc, score: null }, 0).passed).toBe(false);
  });
});

describe("view mappers", () => {
  it("toQueryView renames fields to the UI contract", () => {
    expect(
      toQueryView({
        final_answer: "42",
        original_query: "q",
        reformulated_query: "q2",
        iteration_count: 1,
        documents: [doc],
      }),
    ).toMatchObject({ answer: "42", originalQuery: "q", reformulatedQuery: "q2", iterations: 1 });
  });

  it("toHealthView camel-cases the Phoenix URL", () => {
    expect(toHealthView({ status: "ok", phoenix_url: "http://x:6006" })).toEqual({
      status: "ok",
      phoenixUrl: "http://x:6006",
    });
  });
});
