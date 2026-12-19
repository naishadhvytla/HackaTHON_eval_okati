import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import type { Schema } from "@/api/client";

import { answer, renderPage } from "../../../../../tests/person";

import { ReviewPage } from "./review";
import { review } from "./review.fixture";

const { get, roles } = vi.hoisted(() => ({
  get: vi.fn(),
  roles: { current: [] as string[] },
}));
vi.mock("@/api/client", () => ({ api: { GET: get } }));
vi.mock("@/auth/session", () => ({ useAccount: () => ({ data: { roles: roles.current } }) }));

const show = async (data: Schema["ReviewView"], ...as: Schema["Role"][]) => {
  roles.current = as;
  get.mockResolvedValue(answer(data));
  renderPage(<ReviewPage jobId="j-1" />);
  await screen.findByRole("heading", { level: 1 });
};

beforeEach(() => vi.clearAllMocks());

describe("the comparison", () => {
  test("opens the evidence as plain text, and shows what does not exist without a link", async () => {
    await show(review(), "JUDGE");
    await userEvent.click(screen.getByRole("button", { name: /^F1:p1:1\s+evidence of evaluator B for Idea$/ }));
    const dialog = screen.getByRole("dialog", { name: "F1:p1:1: page 1" });
    expect(dialog.textContent).toContain("It <b>works</b>.");
    expect(screen.queryByRole("button", { name: /^F9:gone:1/ })).toBeNull();
    expect(screen.getAllByText("F9:gone:1")).not.toHaveLength(0);
  });

  test("says that there is nothing to compare if one evaluator gave no score", async () => {
    await show(review({ sa: null, sb: null, d: null }), "JUDGE");
    expect(screen.getByText("There are no two totals to compare.")).toBeDefined();
    expect(screen.queryByRole("img")).toBeNull();
  });

  test("a brief says that an AI wrote it, and comes after both evaluations", async () => {
    const brief = {
      model: "adviser",
      criteria: [
        {
          criterion_id: "C1",
          a_view: "It looks at the <b>test</b>.",
          b_view: "It looks at the idea.",
          a_relies_on: ["F1:p1:1"],
          b_relies_on: ["F9:gone:1"],
        },
      ],
      open_questions: ["Was the test done on campus?"],
    };
    await show(review({ brief }), "JUDGE");
    const summary = screen.getByText("Both views in short");
    const details = summary.closest("details")!;
    expect(details.open).toBe(false);
    const comparison = screen.getByRole("region", { name: "Criterion by criterion" });
    const isAfter = comparison.compareDocumentPosition(details) & Node.DOCUMENT_POSITION_FOLLOWING;
    expect(isAfter).not.toBe(0);
    await userEvent.click(summary);
    expect(details.textContent).toContain("Written by an AI (adviser)");
    expect(details.textContent).toContain("Evaluator A: It looks at the <b>test</b>.");
    expect(details.textContent).toContain("Was the test done on campus?");
    await userEvent.click(screen.getByRole("button", { name: /^F1:p1:1\s+in the brief/ }));
    expect(screen.getByRole("dialog").textContent).toContain("It <b>works</b>.");
  });

  test("without a brief there is no empty place for it", async () => {
    await show(review(), "JUDGE");
    expect(screen.queryByText("Both views in short")).toBeNull();
  });

  test("shows every part that could not be read once", async () => {
    const issues = ["F1:CORRUPT", "F2:ENCRYPTED"];
    await show(review({ issues, reasons: ["BUDGET_CAP", "EVIDENCE_INCOMPLETE:F1:CORRUPT"] }));
    const why = screen.getByRole("region", { name: "Why a judge is needed" });
    expect(within(why).getAllByRole("listitem")).toHaveLength(3);
  });

  test.each<[string, Partial<Schema["ReviewView"]>, Schema["Role"], string | null]>([
    ["a judge decides", {}, "JUDGE", "Your decision"],
    ["an organizer only reads before that", {}, "ORGANIZER", null],
    ["an organizer corrects afterwards", { state: "FINALIZED" }, "ORGANIZER", "Correct the score"],
    ["a judge does not correct", { state: "FINALIZED" }, "JUDGE", null],
    [
      "a judge answers a spot check",
      { state: "AUTO_FINALIZED", reasons: [], spot_check: { outcome: null, note: null, checked_at: null } },
      "JUDGE",
      "Is this score right?",
    ],
    [
      "a spot check is answered once",
      { state: "AUTO_FINALIZED", reasons: [], spot_check: { outcome: "AGREES", note: null, checked_at: "2026-12-17T10:00:00Z" } },
      "JUDGE",
      null,
    ],
  ])("%s", async (_, changes, role, expected) => {
    await show(review(changes), role);
    const forms = ["Your decision", "Correct the score", "Is this score right?"];
    for (const form of forms) {
      expect(screen.queryAllByText(form).length > 0, form).toBe(form === expected);
    }
  });
});
