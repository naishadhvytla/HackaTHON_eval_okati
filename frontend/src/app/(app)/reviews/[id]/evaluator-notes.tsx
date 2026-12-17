import type { Schema } from "@/api/client";
import { Written } from "@/components/page";
import { checkInWords } from "@/lib/reasons";

type Evaluation = Schema["EvaluationView"];

const STATES: Record<string, string> = {
  VALID: "Answered, and passed all checks",
  INVALID: "Answered, but failed a check",
  FAILED: "Did not answer",
  MISSING: "Was not asked",
};

/** The evaluators themselves: what they said about the whole, and what went wrong. */
export function EvaluatorNotes({ review }: { review: Schema["ReviewView"] }) {
  return (
    <section aria-labelledby="evaluators">
      <h2 id="evaluators" className="mb-4 text-lg font-bold">
        About the two evaluations
      </h2>
      <div className="grid gap-8 lg:grid-cols-2">
        <One name="A" evaluation={review.evaluation_a} />
        <One name="B" evaluation={review.evaluation_b} />
      </div>
    </section>
  );
}

function One({ name, evaluation }: { name: string; evaluation: Evaluation }) {
  const state = STATES[evaluation.validation_status ?? evaluation.outcome] ?? evaluation.outcome;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <div>
        <h3 className="font-bold">Evaluator {name}</h3>
        <p className="text-sm text-quiet">
          {evaluation.model} by {evaluation.provider}, {evaluation.attempts}{" "}
          {evaluation.attempts === 1 ? "try" : "tries"}
        </p>
        <p>
          {state}
          {evaluation.failure_kind !== null && ` (${evaluation.failure_kind})`}.
        </p>
      </div>
      {evaluation.failed_gates.map((gate) => (
        <p key={gate.name} className="text-sm">
          <strong>Failed: {checkInWords(gate.name)}.</strong> {[...gate.reasons, ...gate.details].join("; ")}
        </p>
      ))}
      {evaluation.overall_feedback !== null && <Written>{evaluation.overall_feedback}</Written>}
      <Points title="Strong" points={evaluation.strengths} />
      <Points title="To improve" points={evaluation.improvements} />
      {evaluation.raw_output !== null && (
        <details>
          <summary className="cursor-pointer font-semibold">
            The answer exactly as it came, not used for any score
          </summary>
          <pre
            tabIndex={0}
            className="mt-2 max-h-96 overflow-auto rounded-md bg-field p-3 text-xs break-words whitespace-pre-wrap"
          >
            {evaluation.raw_output}
          </pre>
        </details>
      )}
    </div>
  );
}

function Points({ title, points }: { title: string; points: readonly string[] }) {
  if (points.length === 0) return null;
  return (
    <div>
      <h4 className="font-semibold">{title}</h4>
      <ul className="list-disc pl-5">
        {points.map((point) => (
          <li key={point}>{point}</li>
        ))}
      </ul>
    </div>
  );
}
