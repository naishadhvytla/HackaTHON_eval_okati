import type { Schema } from "@/api/client";
import { Written } from "@/components/page";
import { moment } from "@/lib/dates";

const CHECKS: Record<Schema["SpotCheckOutcome"], string> = {
  AGREES: "The judge agrees with this result.",
  DISAGREES: "The judge disagrees with this result.",
};

/** The score that counts now, and how it came about. */
export function Outcome({ review }: { review: Schema["ReviewView"] }) {
  const { score, decision, spot_check: check, corrections } = review;
  if (review.state === "SENT_FOR_REVIEW") return null;
  return (
    <section aria-labelledby="result" className="flex flex-col gap-4 rounded-lg bg-human-field p-5">
      <h2 id="result" className="text-lg font-bold">
        Result
      </h2>
      <p>
        {score === null ? (
          <strong className="text-lg">No score</strong>
        ) : (
          <>
            <strong className="text-2xl">{score}</strong> of 100 marks
          </>
        )}
      </p>
      {decision === null ? (
        <p>Average of the two evaluators, by the rule.</p>
      ) : (
        <div>
          <h3 className="font-bold">A judge decided on {moment(decision.finalized_at)}</h3>
          <Written>{decision.justification}</Written>
          {decision.student_comment !== null && (
            <>
              <h4 className="mt-2 font-semibold">For the team</h4>
              <Written>{decision.student_comment}</Written>
            </>
          )}
          {decision.judge_notes !== null && (
            <>
              <h4 className="mt-2 font-semibold">Notes the team does not see</h4>
              <Written>{decision.judge_notes}</Written>
            </>
          )}
        </div>
      )}
      {check !== null && (
        <div>
          <h3 className="font-bold">Spot check</h3>
          <p>{check.outcome === null ? "A judge has to check it." : CHECKS[check.outcome]}</p>
          {check.note !== null && <Written>{check.note}</Written>}
        </div>
      )}
      {corrections.length > 0 && (
        <div>
          <h3 className="font-bold">Corrections</h3>
          <ul className="flex flex-col gap-2">
            {corrections.map((correction) => (
              <li key={correction.corrected_at}>
                <strong>
                  {correction.previous_score ?? "No score"} to {correction.new_score}
                </strong>{" "}
                on {moment(correction.corrected_at)}
                <Written>{correction.justification}</Written>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
