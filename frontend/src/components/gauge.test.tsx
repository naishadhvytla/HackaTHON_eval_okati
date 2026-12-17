import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { Gauge, distance } from "./gauge";

describe("the distance between two readings", () => {
  // Browsers calculate 85.01 - 80 as 5.010000000000005. The gauge must not.
  test.each([
    ["80", "85", "5.00"],
    ["80", "85.01", "5.01"],
    ["85.01", "80", "5.01"],
    ["78", "85", "7.00"],
    ["82.125", "82.125", "0.00"],
    ["80", "84.995", "4.995"],
  ])("%s and %s differ by %s", (a, b, expected) => {
    expect(distance(a, b)).toBe(expected);
  });
});

describe("the gauge", () => {
  test("says in words what it draws", () => {
    render(<Gauge a="80" b="85.01" d="5.01" threshold="5.00" />);
    const picture = screen.getByRole("img");
    expect(picture.getAttribute("aria-label")).toBe(
      "Evaluator A gave 80, evaluator B gave 85.01. They differ by 5.01 marks, more than the 5.00 allowed.",
    );
  });

  test("a difference of exactly the threshold is within it", () => {
    render(<Gauge a="80" b="85" d="5" threshold="5.00" />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("within the 5.00 allowed");
  });

  test("says which reading is missing", () => {
    render(<Gauge a={null} b="81" d={null} threshold="5.00" />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toBe(
      "Evaluator A gave no usable score, evaluator B gave 81. They cannot be compared.",
    );
  });

  test.each([
    ["5", "fill-human"],
    ["5.01", "fill-alert"],
  ])("a difference of %s has its own colour", (d, colour) => {
    const { container } = render(<Gauge a="80" b="85" d={d} threshold="5.00" />);
    expect(container.querySelector("rect")?.getAttribute("class")).toBe(colour);
  });
});
