"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Schema } from "@/api/client";
import { problemFrom, unwrap } from "@/api/problem";
import { Confirm } from "@/components/ui/confirm";
import { Field, TextField } from "@/components/ui/field";
import { Problem } from "@/components/ui/notice";
import { announce } from "@/lib/announce";
import { isNumber } from "@/lib/decimal";
import { useWork } from "@/lib/use-work";

/** For the organizer and administrators. The old score stays in the record. */
export function CorrectionForm({ review }: { review: Schema["ReviewView"] }) {
  const queries = useQueryClient();
  const [score, setScore] = useState("");
  const [reason, setReason] = useState("");
  const { error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);

  async function correct() {
    const isDone = await run(() =>
      unwrap(
        api.POST("/submissions/{submission_id}/corrections", {
          params: { path: { submission_id: review.submission_id } },
          body: { previous_score: review.score, new_score: score, justification: reason },
        }),
      ),
    );
    if (isDone) {
      announce("The score is corrected.");
      await queries.invalidateQueries({ queryKey: ["reviews", review.job_id] });
      await queries.invalidateQueries({ queryKey: ["hackathon"] });
    }
  }

  return (
    <details className="rounded-lg bg-field p-5">
      <summary className="cursor-pointer text-lg font-bold">Correct the score</summary>
      <div className="mt-4 flex flex-col gap-4">
        <Field
          label="New score"
          hint={`Now it is ${review.score ?? "empty"}.`}
          inputMode="decimal"
          value={score}
          onChange={(event) => setScore(event.target.value.trim())}
          error={problem?.messageFor("new_score")}
        />
        <TextField
          label="Reason"
          hint="At least 30 characters. It is stored for good; the team does not see it."
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problem?.messageFor("justification")}
        />
        {problem !== null && <Problem error={problem} />}
        <Confirm
          action="Correct the score"
          busy="Saving…"
          title={`Change the score from ${review.score ?? "empty"} to ${score}?`}
          disabled={!isNumber(score) || reason.trim() === ""}
          onConfirm={correct}
        >
          <p>If the result is released already, the team gets an email that it has changed.</p>
        </Confirm>
      </div>
    </details>
  );
}
