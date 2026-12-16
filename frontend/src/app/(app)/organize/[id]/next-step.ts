import type { Schema } from "@/api/client";

type Counts = Schema["SubmissionPage"]["counts"];
type State = Schema["SubmissionState"];

export type Step =
  | "SET_DATES"
  | "PUBLISH"
  | "APPROVE_RUBRIC"
  | "WAIT_FOR_DEADLINE"
  | "CLOSE"
  | "START"
  | "NOTHING_SUBMITTED"
  | "WAIT_FOR_EVALUATION"
  | "RELEASE"
  | "COMPLETE"
  | "DONE";

interface Situation {
  hackathon: Pick<
    Schema["HackathonView"],
    "state" | "starts_at" | "submission_deadline"
  >;
  hasApprovedRubric: boolean;
  counts: Counts;
  now: Date;
}

const count = (counts: Counts, ...states: State[]) =>
  states.reduce((total, state) => total + (counts[state] ?? 0), 0);

/** What the organizer has to do next. The server checks every step again. */
export function nextStep({ hackathon, hasApprovedRubric, counts, now }: Situation): Step {
  const { state, starts_at: start, submission_deadline: deadline } = hackathon;
  switch (state) {
    case "DRAFT":
      return start === null || deadline === null ? "SET_DATES" : "PUBLISH";
    case "PUBLISHED":
      if (deadline !== null && new Date(deadline) <= now) return "CLOSE";
      return hasApprovedRubric ? "WAIT_FOR_DEADLINE" : "APPROVE_RUBRIC";
    case "SUBMISSIONS_CLOSED":
      if (count(counts, "SUBMITTED") === 0) return "NOTHING_SUBMITTED";
      return hasApprovedRubric ? "START" : "APPROVE_RUBRIC";
    case "EVALUATION": {
      if (count(counts, "SUBMITTED") > 0) return "START";
      if (count(counts, "UNDER_EVALUATION") > 0) return "WAIT_FOR_EVALUATION";
      const isOpen = count(
        counts,
        "AUTO_FINALIZED",
        "PENDING_HUMAN_REVIEW",
        "UNSUPPORTED",
        "FINALIZED",
      );
      return isOpen > 0 ? "RELEASE" : "COMPLETE";
    }
    case "COMPLETED":
      return "DONE";
  }
}
