// @vitest-environment node
import { describe, expect, it, vi } from "vitest";
import { logger } from "@/lib/server/logger";

describe("logger", () => {
  it("writes one JSON line per entry with time, level, message and fields", () => {
    vi.stubEnv("LOG_LEVEL", "debug");
    const out = vi.spyOn(console, "log").mockImplementation(() => {});
    logger.info("hello", { requestId: "r1" });

    const entry = JSON.parse(out.mock.calls[0][0]);
    expect(entry).toMatchObject({ level: "info", message: "hello", requestId: "r1" });
    expect(new Date(entry.time).toString()).not.toBe("Invalid Date");
  });

  it("routes levels to the matching console method", () => {
    vi.stubEnv("LOG_LEVEL", "debug");
    const log = vi.spyOn(console, "log").mockImplementation(() => {});
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    logger.debug("d");
    logger.warn("w");
    logger.error("e");

    expect(log).toHaveBeenCalledTimes(1);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(error).toHaveBeenCalledTimes(1);
  });

  it("suppresses entries below LOG_LEVEL", () => {
    vi.stubEnv("LOG_LEVEL", "error");
    const log = vi.spyOn(console, "log").mockImplementation(() => {});
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    logger.debug("d");
    logger.info("i");
    logger.warn("w");
    logger.error("e");

    expect(log).not.toHaveBeenCalled();
    expect(warn).not.toHaveBeenCalled();
    expect(error).toHaveBeenCalledTimes(1);
  });
});
