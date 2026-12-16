import { describe, expect, test } from "vitest";

import { distance, isAbove, isNumber, isSame, sum } from "./decimal";

describe("exact marks", () => {
  test("sums do not drift", () => {
    expect(sum(["0.1", "0.2"])).toBe("0.3");
    expect(sum(["33.3", "33.3", "33.4"])).toBe("100");
    expect(sum([])).toBe("0");
  });

  test("exactly the limit is not above it", () => {
    expect(isAbove("5", "5.00")).toBe(false);
    expect(isAbove("5.000000000000000000000001", "5.00")).toBe(true);
  });

  test("the same number can be written in several ways", () => {
    expect(isSame("81.50", "81.5")).toBe(true);
    expect(isSame("81.5", "81.4")).toBe(false);
  });

  test("small distances keep their zeros", () => {
    expect(distance("5.001", "5")).toBe("0.001");
  });

  test.each(["", "a", "-1", "1e3", "1,5", ".5", "1."])("%j is no plain number", (value) => {
    expect(isNumber(value)).toBe(false);
    expect(() => sum([value])).toThrow(RangeError);
  });
});
