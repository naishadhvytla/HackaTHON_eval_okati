import type { Schema } from "@/api/client";

/** The names of states and roles, the same everywhere. */

export const ROLE_NAMES: Record<Schema["Role"], string> = {
  STUDENT: "Student",
  ORGANIZER: "Organizer",
  JUDGE: "Judge",
  ADMINISTRATOR: "Administrator",
};

export const HACKATHON_STATES: Record<Schema["HackathonState"], string> = {
  DRAFT: "Draft",
  PUBLISHED: "Open",
  SUBMISSIONS_CLOSED: "Submissions closed",
  EVALUATION: "Being evaluated",
  COMPLETED: "Completed",
};

export const SUBMISSION_STATES: Record<Schema["SubmissionState"], string> = {
  DRAFT: "Draft",
  SUBMITTED: "Submitted",
  UNDER_EVALUATION: "Being evaluated",
  AUTO_FINALIZED: "Scored by the rule",
  PENDING_HUMAN_REVIEW: "Waiting for a judge",
  UNSUPPORTED: "Nothing readable",
  FINALIZED: "Scored by a judge",
  RELEASED: "Released",
};

export const WAITING_FOR: Record<Schema["WaitingFor"], string> = {
  EVALUATION: "Evaluation",
  JUDGE: "A judge's decision",
  SPOT_CHECK_DRAW: "Drawing the spot check",
  SPOT_CHECK: "A judge's spot check",
  CORRECTION: "Your answer to the judge",
};
