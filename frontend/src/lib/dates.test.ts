import { describe, expect, test } from "vitest";

import { timeLeft } from "./dates";

const NOW = new Date("2026-12-17T12:00:00Z");

describe("the time that is left", () => {
  test.each([
    ["2026-12-22T13:00:00Z", "5 days"],
    ["2026-12-18T13:00:00Z", "25 hours"],
    ["2026-12-17T13:30:00Z", "90 minutes"],
    ["2026-12-17T12:01:30Z", "1 minute"],
    ["2026-12-17T12:00:10Z", "1 minute"],
    ["2026-12-17T12:00:00Z", null],
    ["2026-12-16T12:00:00Z", null],
  ])("until %s it is %s", (deadline, expected) => {
    expect(timeLeft(deadline, NOW)).toBe(expected);
  });
});
