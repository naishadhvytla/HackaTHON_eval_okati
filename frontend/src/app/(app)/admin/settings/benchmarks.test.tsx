import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { change, requests, serve } from "../../../../../tests/fake-api";
import { renderPage } from "../../../../../tests/person";

import { Benchmarks } from "./benchmarks";
import { metricsOf, percent } from "./metrics";

vi.mock("@/api/client", async () => (await import("../../../../../tests/fake-api")).client);

const METRICS = {
  graded: 24,
  scored: 23,
  adversarial: 5,
  obstacles: [],
  targets: [
    { key: "mean_absolute_error", value: "3.250", is_met: true },
    { key: "within_5", value: "0.870", is_met: true },
    { key: "rank_correlation", value: "0.912", is_met: true },
    { key: "agreed_but_wrong", value: "0.105", is_met: false },
    { key: "injections_caught", value: "1.000", is_met: true },
  ],
};
const RUN = {
  id: "b-1",
  created_at: "2026-12-17T10:00:00Z",
  model_a: "model-a",
  model_b: "model-b",
  prompt_version: "p1",
  gold_set: "f".repeat(64),
  metrics: METRICS,
  meets_all: false,
  is_present: true,
  approval: null,
};
const ROUTE = "POST /admin/benchmarks/{run_id}/approval";

beforeEach(() => serve({ "GET /admin/benchmarks": { runs: [RUN] }, [ROUTE]: undefined }));

describe("the benchmarks", () => {
  test("show each target with its result and whether it is met", async () => {
    renderPage(<Benchmarks />);
    const row = await screen.findByRole("row", { name: /^Evaluators agree/ });
    expect(row.textContent).toContain("10.5%at most 10%missed");
    expect(screen.getByRole("row", { name: /^Mean distance/ }).textContent).toContain("3.250");
    expect(screen.getByRole("row", { name: /^Attempts/ }).textContent).toContain("100%100%met");
    expect(screen.getByText("Misses a target")).toBeDefined();
  });

  test("an exception needs a reason and a second press", async () => {
    const user = userEvent.setup();
    renderPage(<Benchmarks />);
    const approve = await screen.findByRole("button", { name: "Approve the exception" });
    expect(approve).toHaveProperty("disabled", true);
    const reason = "The dean has approved this trial run.";
    await user.type(screen.getByLabelText("Reason for the exception"), reason);
    await user.click(approve);
    expect(requests(ROUTE)).toHaveLength(0);
    const dialog = screen.getByRole("dialog");
    expect(dialog.textContent).toContain("without a person having seen them");
    await user.click(within(dialog).getByRole("button", { name: "Approve the exception" }));
    await waitFor(() => expect(requests(ROUTE)).toHaveLength(1));
    expect(requests(ROUTE)[0]).toMatchObject({
      params: { path: { run_id: "b-1" } },
      body: { justification: reason },
    });
  });

  test("a run that meets everything is accepted without a reason", async () => {
    const user = userEvent.setup();
    const approval = { approved_at: RUN.created_at, is_exception: false, justification: null };
    change({
      "GET /admin/benchmarks": { runs: [{ ...RUN, meets_all: true }] },
      [ROUTE]: () => {
        change({ "GET /admin/benchmarks": { runs: [{ ...RUN, meets_all: true, approval }] } });
      },
    });
    renderPage(<Benchmarks />);
    expect(screen.queryByText("Approve an exception")).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Accept this benchmark" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Accept this benchmark" }));
    expect(await screen.findByText("Accepted")).toBeDefined();
    expect(requests(ROUTE)[0]?.body).toEqual({ justification: null });
  });

  test.each([
    [{ is_present: false }, "For other models or another prompt"],
    [{}, "Exception approved"],
  ])("an approved run says whether it counts", async (changes, state) => {
    const approval = { approved_at: RUN.created_at, is_exception: true, justification: "Trial." };
    serve({ "GET /admin/benchmarks": { runs: [{ ...RUN, ...changes, approval }] } });
    renderPage(<Benchmarks />);
    expect(await screen.findByText(state)).toBeDefined();
    expect(screen.getByText(/: Trial\.$/)).toBeDefined();
  });

  test("numbers in an unknown form are not shown as something else", async () => {
    serve({ "GET /admin/benchmarks": { runs: [{ ...RUN, metrics: { targets: "x" } }] } });
    renderPage(<Benchmarks />);
    expect(await screen.findByText("The numbers of this run cannot be shown.")).toBeDefined();
    expect(metricsOf({ ...METRICS, targets: [{ key: "new" }] })).toBeNull();
  });

  test("without any run the page says what to do", async () => {
    serve({ "GET /admin/benchmarks": { runs: [] } });
    renderPage(<Benchmarks />);
    expect(await screen.findByText(/^There is no benchmark yet/)).toBeDefined();
  });
});

test.each([
  ["0.000", "0%"],
  ["0.100", "10%"],
  ["0.105", "10.5%"],
  ["0.055", "5.5%"],
  ["1.000", "100%"],
  ["unknown", "unknown"],
])("%s as a share is %s", (share, expected) => {
  expect(percent(share)).toBe(expected);
});
