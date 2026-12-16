import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { OutsideLink } from "./outside-link";

describe("a link that a team typed in", () => {
  test("shows its whole address and tells the other page nothing", () => {
    render(<OutsideLink href="https://example.org/demo" />);
    const link = screen.getByRole("link");
    expect(link.textContent).toContain("https://example.org/demo");
    expect(link.getAttribute("rel")).toContain("noopener noreferrer");
  });

  test.each(["javascript:alert(1)", "http://example.org", "data:text/html,x"])(
    "%s stays text",
    (href) => {
      render(<OutsideLink href={href} />);
      expect(screen.queryByRole("link")).toBeNull();
      expect(screen.getByText(href)).toBeDefined();
    },
  );
});
