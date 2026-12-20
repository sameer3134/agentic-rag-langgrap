import { describe, expect, it } from "vitest";
import { validateUserName } from "@/lib/user";

describe("validateUserName", () => {
  it("trims and accepts names with a letter or digit", () => {
    expect(validateUserName("  Alice B. ")).toEqual({ ok: true, name: "Alice B." });
    expect(validateUserName("42")).toEqual({ ok: true, name: "42" });
    expect(validateUserName("a".repeat(64))).toMatchObject({ ok: true });
  });

  it.each([[undefined], [null], [""], ["   "], [5]])("rejects empty or non-string %s", (value) => {
    expect(validateUserName(value)).toEqual({ ok: false, error: "Enter a name for your workspace." });
  });

  it("rejects over-long names and names without ASCII letters or digits", () => {
    expect(validateUserName("a".repeat(65))).toMatchObject({ ok: false, error: expect.stringContaining("at most 64") });
    expect(validateUserName("!!! ---")).toMatchObject({ ok: false, error: expect.stringContaining("letter or digit") });
    expect(validateUserName("李雷")).toMatchObject({ ok: false });
  });
});
