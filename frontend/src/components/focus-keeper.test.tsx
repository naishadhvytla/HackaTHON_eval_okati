import { act, render, screen } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, expect, test, vi } from "vitest";

import { FocusKeeper } from "./focus-keeper";

const { path } = vi.hoisted(() => ({ path: { current: "/a" } }));
vi.mock("next/navigation", () => ({ usePathname: () => path.current }));

const aMoment = () => act(() => new Promise((resolve) => setTimeout(resolve, 80)));

function Page() {
  const [isDone, setIsDone] = useState(false);
  return (
    <main id="content" tabIndex={-1}>
      <FocusKeeper />
      <h1>Page</h1>
      <section>
        <h2>Your decision</h2>
        {isDone ? <p>84.5</p> : <button onClick={() => setIsDone(true)}>Decide</button>}
      </section>
      <button>Other</button>
    </main>
  );
}

beforeEach(() => {
  path.current = "/a";
});

test("when the pressed button is gone, the focus goes to its part of the page", async () => {
  render(<Page />);
  screen.getByText("Decide").focus();
  act(() => screen.getByText("Decide").click());
  await aMoment();
  expect(document.activeElement).toBe(screen.getByRole("heading", { level: 2 }));
});

test("somebody who went on to something else is left alone", async () => {
  render(<Page />);
  screen.getByText("Decide").focus();
  act(() => {
    screen.getByText("Decide").click();
    screen.getByText("Other").focus();
  });
  await aMoment();
  expect(document.activeElement).toBe(screen.getByText("Other"));
});

test("another page starts at its content, the first one at the top", async () => {
  const { rerender } = render(<Page />);
  expect(document.activeElement).toBe(document.body);
  path.current = "/b";
  rerender(<Page />);
  expect(document.activeElement).toBe(screen.getByRole("main"));
});
