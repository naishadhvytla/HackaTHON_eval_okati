"use client";

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { api, type Schema } from "@/api/client";
import { submissionsQuery } from "@/api/organize";
import { unwrap } from "@/api/problem";
import { NotLoaded } from "@/components/page";
import { Pause } from "@/components/pause";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/ui/confirm";
import { Choice } from "@/components/ui/field";
import { Notice } from "@/components/ui/notice";
import { SUBMISSION_STATES, WAITING_FOR } from "@/lib/words";

import { AssignJudge } from "./assign-judge";

type Row = Schema["SubmissionRow"];
type State = Schema["SubmissionState"];

const NEEDS_JUDGE = ["JUDGE", "SPOT_CHECK"];

export function Submissions({ hackathonId }: { hackathonId: string }) {
  const [state, setState] = useState<State | "">("");
  const [page, setPage] = useState(1);
  const [isPaused, setIsPaused] = useState(false);
  const list = useQuery({
    ...submissionsQuery(hackathonId, { ...(state === "" ? {} : { state }), page }),
    placeholderData: keepPreviousData,
    ...(isPaused && { refetchInterval: false }),
  });
  if (list.data === undefined) return <NotLoaded query={list} title="The list did not load" />;

  const { submissions, counts, has_more: hasMore } = list.data;
  const waitsForDraw = submissions.some((row) => row.waiting_for === "SPOT_CHECK_DRAW");
  return (
    <div className="flex flex-col gap-6">
      {waitsForDraw && <DrawSpotCheck hackathonId={hackathonId} />}
      <div className="max-w-xs">
        <Choice
          label="Show"
          value={state}
          onChange={(event) => {
            setPage(1);
            setState(event.target.value as State | "");
          }}
        >
          <option value="">All projects</option>
          {(Object.entries(counts) as [State, number][]).map(([name, number]) => (
            <option key={name} value={name}>
              {SUBMISSION_STATES[name]} ({number})
            </option>
          ))}
        </Choice>
      </div>
      {(counts.UNDER_EVALUATION ?? 0) > 0 && (
        <div>
          <Pause isPaused={isPaused} onChange={setIsPaused} />
        </div>
      )}
      {submissions.length === 0 ? (
        <p>There is no project here.</p>
      ) : (
        <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label="Projects">
          <table className="w-full min-w-3xl text-left">
            <thead className="border-b-2 border-line text-sm text-quiet">
              <tr>
                {["Team", "Project", "State", "Score", "Waits for", "Judge"].map((name) => (
                  <th key={name} scope="col" className="py-2 pr-4 font-semibold">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y-2 divide-field">
              {submissions.map((row) => (
                <Project key={row.id} row={row} hackathonId={hackathonId} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(page > 1 || hasMore) && (
        <div className="flex gap-3">
          <Button look="plain" disabled={page === 1} onClick={() => setPage(page - 1)}>
            Previous
          </Button>
          <Button look="plain" disabled={!hasMore} onClick={() => setPage(page + 1)}>
            Next
          </Button>
        </div>
      )}
    </div>
  );
}

function Project({ row, hackathonId }: { row: Row; hackathonId: string }) {
  const isEvaluated = row.job !== null && row.job.state !== "PENDING";
  const hasTrouble = row.job?.state === "PENDING" && row.job.postponements > 0;
  return (
    <tr className="align-top">
      <th scope="row" className="py-3 pr-4 font-semibold break-words">
        {row.team}
      </th>
      <td className="py-3 pr-4">
        <Link
          href={isEvaluated ? `/reviews/${row.job!.id}` : `/projects/${row.id}`}
          className="break-words underline"
        >
          {row.title ?? "Without a title"}
        </Link>
      </td>
      <td className="py-3 pr-4">
        {SUBMISSION_STATES[row.state]}
        {hasTrouble && (
          <span className="block text-sm">A file could not be read. It is tried again.</span>
        )}
      </td>
      <td className="py-3 pr-4 font-bold">{row.score ?? ""}</td>
      <td className="py-3 pr-4">
        {row.waiting_for !== null && row.state !== "DRAFT" && WAITING_FOR[row.waiting_for]}
        {row.waiting_for === null && row.state !== "RELEASED" && "Ready to release"}
      </td>
      <td className="py-3">
        {row.judge !== null && <span className="mr-3">{row.judge}</span>}
        {row.waiting_for !== null && NEEDS_JUDGE.includes(row.waiting_for) && (
          <AssignJudge hackathonId={hackathonId} row={row} />
        )}
      </td>
    </tr>
  );
}

function DrawSpotCheck({ hackathonId }: { hackathonId: string }) {
  const queries = useQueryClient();

  async function draw() {
    await unwrap(
      api.POST("/hackathons/{hackathon_id}/spot-check", {
        params: { path: { hackathon_id: hackathonId } },
      }),
    );
    await queries.invalidateQueries({ queryKey: ["hackathon", hackathonId] });
  }

  return (
    <Notice title="Draw the spot check before you release results">
      <p className="mb-3 max-w-prose">
        A judge checks a random part of the results on which the two evaluators agreed. The draw
        happens once, when every project is evaluated.
      </p>
      <Confirm
        action="Draw the spot check"
        busy="Drawing…"
        title="Draw the spot check?"
        onConfirm={draw}
      >
        <p>It cannot be repeated, and no further project can be evaluated afterwards.</p>
      </Confirm>
    </Notice>
  );
}
