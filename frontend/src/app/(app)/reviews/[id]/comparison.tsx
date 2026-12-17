import type { Schema } from "@/api/client";
import { Written } from "@/components/page";

type Review = Schema["ReviewView"];
type Criterion = Schema["CriterionView"];
type Assessment = Schema["AssessmentView"];

interface ComparisonProps {
  review: Review;
  onOpen: (unitId: string) => void;
}

const LOOK = {
  A: "border-reading-a bg-reading-a-field",
  B: "border-reading-b bg-reading-b-field",
} as const;

/** One criterion after the other, A on the left and B on the right. */
export function Comparison({ review, onOpen }: ComparisonProps) {
  const known = new Set(review.evidence.map((unit) => unit.unit_id));
  return (
    <section aria-labelledby="comparison">
      <h2 id="comparison" className="mb-4 text-lg font-bold">
        Criterion by criterion
      </h2>
      <div className="flex flex-col gap-8">
        {review.criteria.map((criterion) => (
          <article key={criterion.criterion_id} aria-label={criterion.name}>
            <Head criterion={criterion} />
            <div className="grid gap-3 lg:grid-cols-2">
              {(["A", "B"] as const).map((name) => (
                <Side
                  key={name}
                  name={name}
                  criterion={criterion.name}
                  assessment={name === "A" ? criterion.a : criterion.b}
                  max={criterion.max_marks}
                  known={known}
                  onOpen={onOpen}
                />
              ))}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function Head({ criterion }: { criterion: Criterion }) {
  return (
    <div className="mb-2 flex flex-wrap items-baseline gap-x-4">
      <h3 className="text-base font-bold">
        {criterion.name}{" "}
        <span className="font-normal text-quiet">
          ({criterion.criterion_id}, up to {criterion.max_marks} marks)
        </span>
      </h3>
      {criterion.gap !== null && (
        <p className={criterion.is_gap_above_limit ? "font-bold text-alert" : "text-quiet"}>
          {criterion.gap} apart{criterion.is_gap_above_limit && ", more than the limit"}
        </p>
      )}
      {criterion.description !== "" && (
        <p className="w-full max-w-prose text-sm whitespace-pre-wrap">{criterion.description}</p>
      )}
    </div>
  );
}

interface SideProps {
  name: "A" | "B";
  criterion: string;
  assessment: Assessment | null;
  max: string;
  known: ReadonlySet<string>;
  onOpen: (unitId: string) => void;
}

function Side({ name, criterion, assessment, max, known, onOpen }: SideProps) {
  return (
    <div className={`rounded-md border-l-8 p-4 ${LOOK[name]}`}>
      <p className="mb-1">
        <span className="font-bold">Evaluator {name}</span>
        {assessment === null ? (
          " gave no usable score."
        ) : (
          <>
            {": "}
            <strong className="text-lg">{assessment.score}</strong> of {max}
          </>
        )}
      </p>
      {assessment !== null && (
        <div className="flex flex-col gap-2">
          <Written>{assessment.justification}</Written>
          {assessment.insufficient_evidence_reason !== null && (
            <p className="text-sm font-semibold">
              Too little evidence: {assessment.insufficient_evidence_reason}
            </p>
          )}
          {assessment.evidence.length > 0 && (
            <p className="text-sm">
              Evidence:{" "}
              {assessment.evidence.map((unitId) =>
                known.has(unitId) ? (
                  <button
                    key={unitId}
                    type="button"
                    onClick={() => onOpen(unitId)}
                    aria-haspopup="dialog"
                    className="mr-3 min-h-7 font-semibold underline"
                  >
                    {unitId}{" "}
                    <span className="sr-only">
                      evidence of evaluator {name} for {criterion}
                    </span>
                  </button>
                ) : (
                  <span key={unitId} className="mr-2">
                    {unitId}
                  </span>
                ),
              )}
            </p>
          )}
          <details className="text-sm">
            <summary className="cursor-pointer">
              Feedback for the team{" "}
              <span className="sr-only">
                from evaluator {name} for {criterion}
              </span>
            </summary>
            <Written>{assessment.feedback}</Written>
          </details>
        </div>
      )}
    </div>
  );
}
