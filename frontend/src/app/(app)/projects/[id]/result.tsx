"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { unwrap } from "@/api/problem";
import { Loading, Written } from "@/components/page";
import { Problem } from "@/components/ui/notice";

const MISSING = "No feedback available";

/** What the team may know after the release (DEC-109). */
export function Result({ projectId }: { projectId: string }) {
  const { data, error, isPending } = useQuery({
    queryKey: ["project", projectId, "result"],
    queryFn: () =>
      unwrap(
        api.GET("/submissions/{submission_id}/result", {
          params: { path: { submission_id: projectId } },
        }),
      ),
  });
  if (isPending) return <Loading />;
  if (error !== null) return <Problem error={error} title="The result did not load" />;
  return (
    <div className="mb-12 flex flex-col gap-10">
      <section aria-label="Score" className="rounded-lg bg-human-field p-6">
        {data.score === null ? (
          <p className="text-lg">
            This project has no score, because nothing in it could be read.
          </p>
        ) : (
          <p>
            <strong className="text-3xl font-bold">{data.score}</strong>{" "}
            <span className="text-lg">of 100 marks</span>
          </p>
        )}
        {data.is_corrected && <p>The score was corrected after the results came out.</p>}
      </section>
      {data.judge_comment !== null && (
        <section>
          <h2 className="mb-1 text-lg font-bold">From the judge</h2>
          <Written>{data.judge_comment}</Written>
        </section>
      )}
      <section>
        <h2 className="mb-1 text-lg font-bold">Feedback for each criterion</h2>
        <p className="mb-4 max-w-prose text-quiet">
          Two AI services wrote it independently of each other, so they may disagree.
        </p>
        <div className="flex flex-col gap-6">
          {data.criteria.map((criterion) => (
            <div key={criterion.name}>
              <h3 className="font-bold">
                {criterion.name}{" "}
                <span className="font-normal text-quiet">up to {criterion.max_marks} marks</span>
              </h3>
              <dl className="mt-1 grid gap-4 md:grid-cols-2">
                {criterion.feedback.map((text, index) => (
                  <div key={index}>
                    <dt className="text-sm font-semibold text-quiet">AI review {index + 1}</dt>
                    <dd className="max-w-prose whitespace-pre-wrap">{text ?? MISSING}</dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </div>
      </section>
      <section className="grid gap-8 md:grid-cols-2">
        {data.reviews.map((review, index) => (
          <div key={index} className="flex flex-col gap-3">
            <h2 className="text-lg font-bold">AI review {index + 1}</h2>
            <Points title="What is strong" points={review.strengths} />
            <Points title="What to improve" points={review.improvements} />
          </div>
        ))}
      </section>
    </div>
  );
}

function Points({ title, points }: { title: string; points: readonly string[] }) {
  return (
    <div>
      <h3 className="font-semibold">{title}</h3>
      {points.length === 0 ? (
        <p>{MISSING}</p>
      ) : (
        <ul className="list-disc pl-5">
          {points.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
