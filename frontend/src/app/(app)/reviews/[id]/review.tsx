"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { projectQuery } from "@/api/queries";
import { useAccount } from "@/auth/session";
import { Gauge } from "@/components/gauge";
import { Loading, NotLoaded, PageHead } from "@/components/page";
import { ProjectDetails } from "@/components/project-details";
import { ProjectFiles } from "@/components/project-files";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Notice, Problem } from "@/components/ui/notice";
import { reasonInWords } from "@/lib/reasons";

import { Brief } from "./brief";
import { Comparison } from "./comparison";
import { CorrectionForm } from "./correction-form";
import { DecisionForm } from "./decision-form";
import { EvaluatorNotes } from "./evaluator-notes";
import { Outcome } from "./outcome";
import { SpotCheckForm } from "./spot-check-form";

export type Review = Schema["ReviewView"];
type Evidence = Schema["EvidenceView"];

export const reviewKey = (jobId: string) => ["reviews", jobId] as const;

export function ReviewPage({ jobId }: { jobId: string }) {
  const { data: account } = useAccount();
  const [shown, setShown] = useState<Evidence | null>(null);
  const query = useQuery({
    queryKey: reviewKey(jobId),
    queryFn: () => unwrap(api.GET("/reviews/{job_id}", { params: { path: { job_id: jobId } } })),
  });
  const review = query.data;
  if (review === undefined) {
    return <NotLoaded query={query} title="This comparison did not load" />;
  }

  const roles = account?.roles ?? [];
  const canCorrect = roles.includes("ORGANIZER") || roles.includes("ADMINISTRATOR");
  const isCheck = review.spot_check !== null;
  const needsDecision = review.state === "SENT_FOR_REVIEW";
  const needsCheck = isCheck && review.spot_check?.outcome === null;
  const isJudge = roles.includes("JUDGE");
  const open = (unitId: string) =>
    setShown(review.evidence.find((unit) => unit.unit_id === unitId) ?? null);

  return (
    <>
      <PageHead title={review.title} part="Comparison">
        {isJudge && (needsDecision || needsCheck) && (
          <p>
            <a href="#your-part" className="font-semibold underline">
              {needsDecision ? "Go to your decision" : "Go to your answer"}
            </a>
          </p>
        )}
      </PageHead>
      <section aria-label="The two totals" className="mb-8 rounded-lg bg-field p-4 sm:p-6">
        {review.d === null ? (
          <p className="text-lg">
            <strong>There are no two totals to compare.</strong> At least one evaluator gave no score
            that counts.
          </p>
        ) : (
          <>
            <Gauge a={review.sa} b={review.sb} d={review.d} threshold={review.threshold} />
            <p className="mt-2 text-lg">
              A gave {review.sa} and B gave {review.sb}. They are{" "}
              <strong>{review.d} marks apart.</strong> Up to {review.threshold} is allowed.
            </p>
          </>
        )}
      </section>
      <div className="grid gap-10 xl:grid-cols-[1fr_24rem]">
        <div className="flex min-w-0 flex-col gap-10">
          <Why review={review} />
          <Comparison review={review} onOpen={open} />
          <EvaluatorNotes review={review} />
          <Brief review={review} onOpen={open} />
          <ProjectItself submissionId={review.submission_id} />
        </div>
        <aside
          id="your-part"
          tabIndex={-1}
          aria-label="Result and decision"
          className="flex flex-col gap-8 xl:sticky xl:top-4 xl:max-h-[calc(100dvh-2rem)] xl:self-start xl:overflow-y-auto"
        >
          <Outcome review={review} />
          {needsDecision && isJudge && <DecisionForm review={review} />}
          {needsCheck && isJudge && <SpotCheckForm jobId={jobId} />}
          {!needsDecision && canCorrect && <CorrectionForm key={review.score} review={review} />}
        </aside>
      </div>
      <Dialog
        title={shown === null ? "" : `${shown.unit_id}: ${shown.location}`}
        isOpen={shown !== null}
        onClose={() => setShown(null)}
      >
        {shown !== null && (
          <div className="flex flex-col items-start gap-4">
            <div
              role="region"
              aria-label="Text of this evidence"
              tabIndex={0}
              className="max-h-[60dvh] w-full overflow-y-auto break-words whitespace-pre-wrap"
            >
              {shown.text}
            </div>
            <Button onClick={() => setShown(null)}>Close</Button>
          </div>
        )}
      </Dialog>
    </>
  );
}

function Why({ review }: { review: Review }) {
  // Usually every issue is a reason too, but not if the budget was used up before.
  const unread = review.issues.map((issue) => `EVIDENCE_INCOMPLETE:${issue}`);
  const reasons = [...new Set([...review.reasons, ...unread])];
  const hasReasons = reasons.length > 0;
  return (
    <section aria-labelledby="why">
      <h2 id="why" className="mb-2 text-lg font-bold">
        {hasReasons ? "Why a judge is needed" : "The two evaluators agree"}
      </h2>
      {hasReasons ? (
        <ul className="list-disc space-y-1 pl-5">
          {reasons.map((reason) => (
            <li key={reason}>{reasonInWords(reason)}</li>
          ))}
        </ul>
      ) : (
        <p>No rule asks for a judge. This result can be the average of both.</p>
      )}
      {review.note !== null && <p className="mt-2 text-sm">From the system: {review.note}</p>}
      {review.flags.length > 0 && (
        <div className="mt-4">
          <Notice kind="alert" title="Text that may try to influence the evaluators">
            <ul className="list-disc pl-5">
              {review.flags.map((flag) => (
                <li key={flag} className="break-words">
                  {flag}
                </li>
              ))}
            </ul>
          </Notice>
        </div>
      )}
      {review.is_text_deleted && (
        <div className="mt-4">
          <Notice>The texts of this project were deleted after 180 days.</Notice>
        </div>
      )}
    </section>
  );
}

/** What the team wrote and uploaded. Loaded only when somebody wants to see it. */
function ProjectItself({ submissionId }: { submissionId: string }) {
  const [isOpen, setIsOpen] = useState(false);
  const project = useQuery({ ...projectQuery(submissionId), enabled: isOpen });
  return (
    <details onToggle={(event) => setIsOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-lg font-bold">The project itself, with its files</summary>
      <div className="mt-4 flex flex-col gap-8">
        {project.isLoading && <Loading />}
        <Problem error={project.error} />
        {project.data && (
          <>
            <ProjectDetails project={project.data} />
            <ProjectFiles project={project.data} />
          </>
        )}
      </div>
    </details>
  );
}
