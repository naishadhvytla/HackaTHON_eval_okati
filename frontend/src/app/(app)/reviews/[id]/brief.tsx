import type { Schema } from "@/api/client";
import { Written } from "@/components/page";

interface BriefProps {
  review: Schema["ReviewView"];
  onOpen: (unitId: string) => void;
}

/**
 * Where the two evaluators differ, described by a third AI (DEC-127).
 *
 * It comes after both evaluations and starts closed, so that judges see the evaluations themselves
 * first. The server has checked that it gives no marks of its own and no advice.
 */
export function Brief({ review, onOpen }: BriefProps) {
  const { brief } = review;
  if (brief === null) return null;
  const known = new Set(review.evidence.map((unit) => unit.unit_id));
  const names = new Map(review.criteria.map((one) => [one.criterion_id, one.name]));

  const relies = (evaluator: "A" | "B", criterion: string, units: readonly string[]) =>
    units.length > 0 && (
      <p className="text-sm">
        {evaluator} relies on:{" "}
        {units.map((unit) =>
          known.has(unit) ? (
            <button
              key={unit}
              type="button"
              aria-haspopup="dialog"
              onClick={() => onOpen(unit)}
              className="mr-3 min-h-7 font-semibold underline"
            >
              {unit}{" "}
              <span className="sr-only">
                in the brief, evaluator {evaluator} for {criterion}
              </span>
            </button>
          ) : (
            <span key={unit} className="mr-3">
              {unit}
            </span>
          ),
        )}
      </p>
    );

  return (
    <details>
      <summary className="cursor-pointer text-lg font-bold">
        Where the two differ, in short
      </summary>
      <p className="mt-2 max-w-prose rounded-md bg-field p-3 text-sm">
        Written by an AI ({brief.model}) that has read both evaluations. It can be wrong. The decision
        is yours.
      </p>
      <dl className="mt-4 flex flex-col gap-4">
        {brief.criteria.map((one) => {
          const name = names.get(one.criterion_id) ?? one.criterion_id;
          return (
            <div key={one.criterion_id}>
              <dt className="font-bold">{name}</dt>
              <dd>
                <Written>{one.difference}</Written>
                {relies("A", name, one.a_relies_on)}
                {relies("B", name, one.b_relies_on)}
              </dd>
            </div>
          );
        })}
      </dl>
      {brief.open_questions.length > 0 && (
        <>
          <h3 className="mt-4 font-bold">Questions you could look into</h3>
          <ul className="list-disc pl-5">
            {brief.open_questions.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>
        </>
      )}
    </details>
  );
}
