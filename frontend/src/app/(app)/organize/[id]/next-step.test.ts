import { describe, expect, test } from "vitest";

import { nextStep, type Step } from "./next-step";

const NOW = new Date("2026-12-17T12:00:00Z");
const BEFORE = "2026-12-10T12:00:00Z";
const AFTER = "2026-12-20T12:00:00Z";

describe("what an organizer has to do next", () => {
  test.each<[string, Parameters<typeof nextStep>[0], Step]>([
    ["a draft without dates", at("DRAFT", null), "SET_DATES"],
    ["a draft with dates", at("DRAFT", AFTER), "PUBLISH"],
    ["open, without a rubric", at("PUBLISHED", AFTER, false), "APPROVE_RUBRIC"],
    ["open, with a rubric", at("PUBLISHED", AFTER), "WAIT_FOR_DEADLINE"],
    ["the deadline has passed", at("PUBLISHED", BEFORE, false), "CLOSE"],
    ["closed, nothing submitted", at("SUBMISSIONS_CLOSED", BEFORE, true, { DRAFT: 3 }), "NOTHING_SUBMITTED"],
    ["closed, without a rubric", at("SUBMISSIONS_CLOSED", BEFORE, false, { SUBMITTED: 1 }), "APPROVE_RUBRIC"],
    ["closed and ready", at("SUBMISSIONS_CLOSED", BEFORE, true, { SUBMITTED: 1 }), "START"],
    ["some were not started", at("EVALUATION", BEFORE, true, { SUBMITTED: 1, RELEASED: 5 }), "START"],
    ["the evaluators work", at("EVALUATION", BEFORE, true, { UNDER_EVALUATION: 1, FINALIZED: 1 }), "WAIT_FOR_EVALUATION"],
    ["results are there", at("EVALUATION", BEFORE, true, { PENDING_HUMAN_REVIEW: 1 }), "RELEASE"],
    ["everything is released", at("EVALUATION", BEFORE, true, { RELEASED: 5, DRAFT: 1 }), "COMPLETE"],
    ["completed", at("COMPLETED", BEFORE), "DONE"],
  ])("%s", (_, situation, expected) => {
    expect(nextStep(situation)).toBe(expected);
  });
});

function at(
  state: Parameters<typeof nextStep>[0]["hackathon"]["state"],
  deadline: string | null,
  hasApprovedRubric = true,
  counts: Parameters<typeof nextStep>[0]["counts"] = {},
): Parameters<typeof nextStep>[0] {
  const hackathon = {
    state,
    starts_at: deadline === null ? null : "2026-12-01T12:00:00Z",
    submission_deadline: deadline,
  };
  return { hackathon, hasApprovedRubric, counts, now: NOW };
}
