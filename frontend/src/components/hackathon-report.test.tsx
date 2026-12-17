import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { change, requests, serve } from "../../tests/fake-api";
import { refusal, renderPage } from "../../tests/person";

import { HackathonReport } from "./hackathon-report";

vi.mock("@/api/client", async () => (await import("../../tests/fake-api")).client);

const GROUPS = ["0 to 1", "over 1 to 2", "over 2 to 3", "over 3 to 4", "over 4 to 5", "over 5 to 10"];
const MODEL = {
  evaluator: "A",
  provider: "one",
  model: "model-a",
  evaluations: 4,
  valid: 2,
  invalid: 1,
  failed: 1,
  failures: { TIMEOUT: 1 },
  attempts: 6,
  prompt_tokens: 1234567,
  completion_tokens: 890,
  attempts_without_tokens: 1,
  cost: "1.25",
};
const REPORT = {
  states: { DRAFT: 1, RELEASED: 4 },
  evaluated: 4,
  auto_finalized: 3,
  to_judge: 1,
  escalation_percent: "25.0",
  reasons: [{ label: "D_ABOVE_THRESHOLD", count: 1 }],
  d_groups: [
    ...GROUPS.map((label) => ({ label, count: label === "over 5 to 10" ? 1 : 0 })),
    { label: "over 10", count: 2 },
  ],
  without_d: 1,
  models: [MODEL, { ...MODEL, evaluator: "B", model: "model-b", failures: {}, failed: 0, cost: null }],
  recorded_cost: null,
  reviews_assigned: 1,
  reviews_decided: 0,
  spot_checks: 2,
  spot_checks_answered: 1,
  spot_checks_disagreed: 0,
  corrected: 0,
};
const ROUTE = "GET /hackathons/{hackathon_id}/report";
const FILE = `${ROUTE}.csv`;

beforeEach(() => serve({ [ROUTE]: REPORT }));
afterEach(() => vi.restoreAllMocks());

test("shows every number with its name", async () => {
  renderPage(<HackathonReport id="h-1" />);
  const results = await screen.findByRole("region", { name: "Results" });
  expect(results.textContent).toContain("Sent to a judge1 (25.0%)");
  expect(results.textContent).toContain("Decided by a judge0 of 1");
  expect(results.textContent).toContain("Spot checks answered1 of 2");
  const row = (name: RegExp) => screen.getByRole("row", { name }).textContent;
  expect(row(/^Tokens read/)).toBe("Tokens read1,234,5671,234,567");
  expect(row(/^No answer/)).toBe("No answer1 (TIMEOUT 1)0");
  expect(row(/^Cost in US dollars/)).toContain("1.25unknown");
  expect(screen.getByText("Recorded cost of all evaluations: unknown.")).toBeDefined();
  expect(screen.getByText("The two totals differ by more than 5 marks.")).toBeDefined();
  expect(screen.getByText(/^1 more has no difference/)).toBeDefined();
});

// The colour only repeats what the words say, and the limit of the rule is marked.
test("the groups beyond the limit are for a judge, in words and in colour", async () => {
  renderPage(<HackathonReport id="h-1" />);
  const beyond = await screen.findByRole("row", { name: /^over 5 to 10/ });
  expect(beyond.textContent).toContain("Always for a judge");
  expect(beyond.querySelector("rect")?.getAttribute("class")).toBe("fill-alert");
  expect(beyond.querySelector("rect")?.getAttribute("width")).toBe("50");
  const within = screen.getByRole("row", { name: /^over 4 to 5/ });
  expect(within.querySelector("rect")?.getAttribute("class")).toBe("fill-human");
});

test("the download keeps the bytes of the server", async () => {
  const user = userEvent.setup();
  const file = new Blob(["\ufeffteam"]);
  const made = vi.fn(() => "blob:x");
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: made, revokeObjectURL: vi.fn() }));
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  change({ [FILE]: refusal("UNAVAILABLE", "Not available at the moment.", 503) });
  renderPage(<HackathonReport id="h-1" />);
  const button = await screen.findByRole("button", { name: "Download as a table (CSV)" });
  await user.click(button);
  expect((await screen.findByRole("alert")).textContent).toContain("Not available");
  expect(click).not.toHaveBeenCalled();
  change({ [FILE]: file });
  await user.click(button);
  await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
  expect(made).toHaveBeenCalledWith(file);
  expect(requests(FILE)[0]).toMatchObject({ parseAs: "blob" });
});

test("before the first evaluation it claims nothing", async () => {
  serve({ [ROUTE]: { ...REPORT, evaluated: 0, states: {} } });
  renderPage(<HackathonReport id="h-1" />);
  expect(await screen.findByText(/^No project is evaluated yet/)).toBeDefined();
  expect(screen.getByText("No team has formed yet.")).toBeDefined();
  expect(screen.queryByRole("region", { name: "Results" })).toBeNull();
});
