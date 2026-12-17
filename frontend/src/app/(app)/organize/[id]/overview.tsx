"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Schema } from "@/api/client";
import { releaseResults, startEvaluations, submissionsQuery } from "@/api/organize";
import { unwrap } from "@/api/problem";
import { hackathonQuery, rubricsQuery } from "@/api/queries";
import { NotLoaded } from "@/components/page";
import { Pause } from "@/components/pause";
import { ButtonLink } from "@/components/ui/button";
import { Confirm } from "@/components/ui/confirm";
import { Notice } from "@/components/ui/notice";
import { moment } from "@/lib/dates";
import { useNow } from "@/lib/use-now";
import { SUBMISSION_STATES } from "@/lib/words";

import { HackathonForm } from "../hackathon-form";

import { nextStep, type Step } from "./next-step";

type Hackathon = Schema["HackathonView"];

export function Overview({ id }: { id: string }) {
  const queries = useQueryClient();
  const now = useNow();
  const [isPaused, setIsPaused] = useState(false);
  const hackathon = useQuery(hackathonQuery(id));
  const rubrics = useQuery(rubricsQuery(id));
  const submissions = useQuery({
    ...submissionsQuery(id),
    ...(isPaused && { refetchInterval: false }),
  });
  if (hackathon.data === undefined) return <NotLoaded query={hackathon} />;
  if (rubrics.data === undefined) return <NotLoaded query={rubrics} />;
  if (submissions.data === undefined) return <NotLoaded query={submissions} />;

  const { counts } = submissions.data;
  const step = nextStep({
    hackathon: hackathon.data,
    hasApprovedRubric: rubrics.data.rubrics.some((rubric) => rubric.state === "APPROVED"),
    counts,
    now,
  });

  async function edit(details: Schema["HackathonDetails"]) {
    const changed = await unwrap(
      api.PUT("/hackathons/{hackathon_id}", {
        params: { path: { hackathon_id: id } },
        body: details,
      }),
    );
    queries.setQueryData(hackathonQuery(id).queryKey, changed);
    await queries.invalidateQueries({ queryKey: ["hackathons"] });
  }

  return (
    <div className="flex flex-col gap-12">
      <div className="grid gap-8 lg:grid-cols-[1fr_20rem]">
        <section aria-labelledby="next" className="rounded-lg bg-field p-6">
          <h2 id="next" className="mb-3 text-lg font-bold">
            What to do next
          </h2>
          <NextStep step={step} hackathon={hackathon.data} />
          {step === "WAIT_FOR_EVALUATION" && <Pause isPaused={isPaused} onChange={setIsPaused} />}
        </section>
        <section aria-labelledby="counts">
          <h2 id="counts" className="mb-2 text-lg font-bold">
            Projects
          </h2>
          {Object.keys(counts).length === 0 && <p>No team has formed yet.</p>}
          <dl className="grid grid-cols-[1fr_auto] gap-x-4">
            {(Object.entries(counts) as [Schema["SubmissionState"], number][]).map(
              ([state, number]) => (
                <div key={state} className="contents">
                  <dt>{SUBMISSION_STATES[state]}</dt>
                  <dd className="text-right font-bold">{number}</dd>
                </div>
              ),
            )}
          </dl>
        </section>
      </div>
      <section aria-labelledby="details">
        <h2 id="details" className="mb-4 text-lg font-bold">
          Details
        </h2>
        <HackathonForm hackathon={hackathon.data} action="Save changes" onSave={edit} />
      </section>
    </div>
  );
}

function NextStep({ step, hackathon }: { step: Step; hackathon: Hackathon }) {
  const queries = useQueryClient();
  const [message, setMessage] = useState<string | null>(null);
  const path = { hackathon_id: hackathon.id };
  const refresh = async () => {
    await queries.invalidateQueries({ queryKey: ["hackathon", hackathon.id] });
    await queries.invalidateQueries({ queryKey: ["hackathons"] });
  };

  async function move(to: "publish" | "close" | "complete") {
    await unwrap(api.POST(`/hackathons/{hackathon_id}/${to}`, { params: { path } }));
    await refresh();
  }

  async function start() {
    try {
      const started = await startEvaluations(hackathon.id);
      setMessage(`${started} evaluations have been started.`);
    } finally {
      // It goes in steps. If a later one fails, the earlier ones have happened all the same.
      await refresh();
    }
  }

  async function release() {
    try {
      const { released, waiting } = await releaseResults(hackathon.id);
      setMessage(`${released} results are released. ${waiting} still wait for something.`);
    } finally {
      await refresh();
    }
  }

  const closeEarly = (
    <Confirm action="Close the submissions" busy="Closing…" title="Close the submissions now?" look={step === "CLOSE" ? "main" : "plain"} onConfirm={() => move("close")}>
      <p>
        {step === "CLOSE"
          ? "The deadline has passed. Teams that have not submitted cannot do so any more."
          : "The deadline has not passed yet. Teams lose the time that was promised to them."}{" "}
        This cannot be undone.
      </p>
    </Confirm>
  );

  return (
    <div className="flex flex-col items-start gap-4">
      {step === "SET_DATES" && <p>Enter the start and the deadline below, and save them.</p>}
      {step === "PUBLISH" && (
        <>
          <p>Students cannot see this hackathon yet.</p>
          <Confirm
            action="Publish"
            busy="Publishing…"
            title="Publish this hackathon?"
            onConfirm={() => move("publish")}
          >
            <p>
              Every student can see it and form teams. Afterwards team sizes can only be widened,
              and it cannot become a draft again.
            </p>
          </Confirm>
        </>
      )}
      {step === "APPROVE_RUBRIC" && (
        <>
          <p>No rubric is approved yet. Teams should know early what they are scored on.</p>
          <ButtonLink href={`/organize/${hackathon.id}/rubric`}>Go to the rubric</ButtonLink>
        </>
      )}
      {step === "WAIT_FOR_DEADLINE" && (
        <p>
          Teams work on their projects until {moment(hackathon.submission_deadline!)}. Nothing is
          left to do for you.
        </p>
      )}
      {(step === "CLOSE" || step === "WAIT_FOR_DEADLINE") && closeEarly}
      {step === "NOTHING_SUBMITTED" && <p>No project was submitted, so nothing can be evaluated.</p>}
      {step === "START" && (
        <>
          <p>The projects are ready for the two evaluators.</p>
          <Confirm
            action="Start the evaluation"
            busy="Starting…"
            title="Start the evaluation?"
            onConfirm={start}
          >
            <p>
              Every submitted project is evaluated once. The rubric is fixed from now on, so that all
              teams are scored in the same way.
            </p>
          </Confirm>
        </>
      )}
      {step === "WAIT_FOR_EVALUATION" && (
        <p>The evaluators are working. This page shows their progress by itself.</p>
      )}
      {step === "RELEASE" && (
        <>
          <p>
            See what each result still waits for. You can release those that are ready at any time.
          </p>
          <div className="flex flex-wrap gap-3">
            <ButtonLink href={`/organize/${hackathon.id}/submissions`}>
              Go to the submissions
            </ButtonLink>
            <Confirm
              action="Release what is ready"
              busy="Releasing…"
              title="Release the results that are ready?"
              look="plain"
              onConfirm={release}
            >
              <p>
                The teams see their score and their feedback, and get an email. This cannot be taken
                back; a score can only be corrected.
              </p>
            </Confirm>
          </div>
        </>
      )}
      {step === "COMPLETE" && (
        <>
          <p>Every result is released.</p>
          <Confirm
            action="Complete this hackathon"
            busy="Completing…"
            title="Complete this hackathon?"
            onConfirm={() => move("complete")}
          >
            <p>Nothing more can be evaluated. Scores can still be corrected.</p>
          </Confirm>
        </>
      )}
      {step === "DONE" && <p>This hackathon is completed. Scores can still be corrected.</p>}
      {message !== null && <Notice kind="good" isNews key={message}>{message}</Notice>}
    </div>
  );
}
