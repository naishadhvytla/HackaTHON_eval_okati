"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Schema } from "@/api/client";
import { problemFrom, unwrap } from "@/api/problem";
import { Confirm } from "@/components/ui/confirm";
import { Field, TextField } from "@/components/ui/field";
import { Problem } from "@/components/ui/notice";
import { announce } from "@/lib/announce";
import { isNumber, isSame, sum } from "@/lib/decimal";
import { useWork } from "@/lib/use-work";

const MIN_REASON = 30;

export function DecisionForm({ review }: { review: Schema["ReviewView"] }) {
  const queries = useQueryClient();
  const [total, setTotal] = useState("");
  const [isDetailed, setIsDetailed] = useState(false);
  const [scores, setScores] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const [notes, setNotes] = useState("");
  const [isUnscored, setIsUnscored] = useState(false);
  const { error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);

  const mayStayUnscored = review.reasons.includes("UNSUPPORTED");
  const given = review.criteria.map(({ criterion_id: id }) => scores[id] ?? "");
  const added = given.every(isNumber) ? sum(given) : null;
  const score = isDetailed ? (added ?? "") : total.trim();
  // Spaces do not count more than once, as on the server.
  const length = reason.trim().replace(/\s+/g, " ").length;
  const isLongEnough = length >= MIN_REASON;

  async function decide() {
    await run(async () => {
      const decided = await unwrap(
        api.POST("/reviews/{job_id}/decision", {
          params: { path: { job_id: review.job_id } },
          body: {
            final_score: isUnscored ? null : score,
            criterion_scores: isDetailed && !isUnscored ? scores : null,
            justification: reason,
            student_comment: comment,
            judge_notes: notes,
          },
        }),
      );
      announce("Your decision is saved.");
      queries.setQueryData(["reviews", review.job_id], decided);
      await queries.invalidateQueries({ queryKey: ["reviews"], exact: true });
    });
  }

  return (
    <section aria-labelledby="decision" className="flex flex-col gap-5 rounded-lg bg-field p-5">
      <h2 id="decision" className="text-lg font-bold">
        Your decision
      </h2>
      {mayStayUnscored && (
        <label className="flex items-start gap-3">
          <input
            type="checkbox"
            checked={isUnscored}
            onChange={(event) => setIsUnscored(event.target.checked)}
            className="mt-1 size-5 accent-ink"
          />
          There is nothing to score, so this project stays without a score.
        </label>
      )}
      {!isUnscored && (
        <>
          <Field
            label="Final score"
            hint={isDetailed ? "The sum of the marks below" : "From 0 to 100, with one decimal at most"}
            inputMode="decimal"
            value={isDetailed ? (added ?? "") : total}
            readOnly={isDetailed}
            onChange={(event) => setTotal(event.target.value)}
            error={problem?.messageFor("final_score")}
          />
          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              checked={isDetailed}
              onChange={(event) => setIsDetailed(event.target.checked)}
              className="mt-1 size-5 accent-ink"
            />
            Give marks for each criterion
          </label>
          {isDetailed && (
            <div className="flex flex-col gap-3">
              {review.criteria.map((criterion) => (
                <Field
                  key={criterion.criterion_id}
                  label={criterion.name}
                  hint={`Up to ${criterion.max_marks}. A gave ${criterion.a?.score ?? "nothing"}, B gave ${criterion.b?.score ?? "nothing"}.`}
                  inputMode="decimal"
                  value={scores[criterion.criterion_id] ?? ""}
                  onChange={(event) =>
                    setScores({ ...scores, [criterion.criterion_id]: event.target.value.trim() })
                  }
                />
              ))}
              {problem?.messageFor("criterion_scores") !== undefined && (
                <p role="alert" className="font-semibold text-alert">
                  {problem.messageFor("criterion_scores")}
                </p>
              )}
            </div>
          )}
        </>
      )}
      <TextField
        label="Reason for this score"
        hint={`At least ${MIN_REASON} characters (${length} so far). The team does not see it.`}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        error={problem?.messageFor("justification")}
      />
      <TextField
        label="Comment for the team (optional)"
        rows={3}
        value={comment}
        onChange={(event) => setComment(event.target.value)}
        error={problem?.messageFor("student_comment")}
      />
      <TextField
        label="Notes for the organizer (optional)"
        hint="The team does not see them."
        rows={2}
        value={notes}
        onChange={(event) => setNotes(event.target.value)}
        error={problem?.messageFor("judge_notes")}
      />
      {problem !== null && <Problem error={problem} />}
      <Confirm
        action="Decide"
        busy="Saving your decision…"
        title={isUnscored ? "Leave this project without a score?" : `Set the score to ${score}?`}
        disabled={!isLongEnough || (!isUnscored && !isNumber(score))}
        onConfirm={decide}
      >
        <p>
          You can decide only once. Afterwards only the organizer or an administrator can correct the
          score.
        </p>
        {!isUnscored && isOutside(score, review) && (
          <p className="font-semibold">This score is not between those of the two evaluators.</p>
        )}
      </Confirm>
    </section>
  );
}

/** Allowed, but worth a second look. */
function isOutside(score: string, { sa, sb }: Schema["ReviewView"]): boolean {
  if (sa === null || sb === null || !isNumber(score)) return false;
  const [value, a, b] = [Number(score), Number(sa), Number(sb)];
  return (value < Math.min(a, b) || value > Math.max(a, b)) && !isSame(score, sa) && !isSame(score, sb);
}
