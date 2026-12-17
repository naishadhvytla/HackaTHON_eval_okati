import type { Schema } from "@/api/client";

type Review = Schema["ReviewView"];

const EVALUATION: Schema["EvaluationView"] = {
  provider: "scripted",
  model: "scripted-a",
  outcome: "COMPLETED",
  attempts: 1,
  failure_kind: null,
  validation_status: "VALID",
  failed_gates: [],
  overall_feedback: "Clear.",
  strengths: [],
  improvements: [],
  raw_output: null,
  prompt_version: "p1",
  suspected_injection: false,
};

const assessed = (score: string): Schema["AssessmentView"] => ({
  score,
  justification: "As F1:p1:1 shows.",
  feedback: "Good.",
  evidence: ["F1:p1:1", "F9:gone:1"],
  insufficient_evidence_reason: null,
});

/** A review that waits for a judge, for tests. */
export function review(changes: Partial<Review> = {}): Review {
  return {
    job_id: "j-1",
    submission_id: "s-1",
    title: "Queue Helper",
    state: "SENT_FOR_REVIEW",
    sa: "80",
    sb: "85.01",
    d: "5.01",
    threshold: "5.00",
    reasons: ["D_ABOVE_THRESHOLD"],
    flags: [],
    note: null,
    score: null,
    criteria: [
      {
        criterion_id: "C1",
        name: "Idea",
        description: "",
        max_marks: "60.1",
        a: assessed("48"),
        b: assessed("53.01"),
        gap: "5.01",
        is_gap_above_limit: false,
      },
      {
        criterion_id: "C2",
        name: "Impact",
        description: "",
        max_marks: "39.9",
        a: assessed("32"),
        b: null,
        gap: null,
        is_gap_above_limit: false,
      },
    ],
    evaluation_a: EVALUATION,
    evaluation_b: EVALUATION,
    evidence: [
      {
        unit_id: "F1:p1:1",
        kind: "TEXT",
        source_file: "F1",
        location: "page 1",
        text: "It <b>works</b>.",
      },
    ],
    decision: null,
    spot_check: null,
    corrections: [],
    is_text_deleted: false,
    issues: [],
    brief: null,
    ...changes,
  };
}
