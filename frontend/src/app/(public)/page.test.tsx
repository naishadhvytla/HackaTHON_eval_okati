import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { TryTheRule } from "./try-the-rule";

describe("trying out the rule", () => {
  test("exactly 5 marks apart needs no judge, half a mark more does", () => {
    render(<TryTheRule />);
    expect(screen.getByText(/at most 5/).textContent).toContain("5.00 marks apart.");
    fireEvent.change(screen.getByLabelText(/Evaluator B/), { target: { value: "85.5" } });
    expect(screen.getByText(/a judge decides/).textContent).toContain("5.50 marks apart.");
  });
});
