"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { Loading, PageHead, State } from "@/components/page";
import { Problem } from "@/components/ui/notice";
import { moment } from "@/lib/dates";

type Queued = Schema["QueuedReview"];

const KINDS: Record<Queued["kind"], string> = {
  DECISION: "Set the score",
  SPOT_CHECK: "Check the result",
};

export function Queue() {
  const { data, error, isPending } = useQuery({
    queryKey: ["reviews"],
    queryFn: () => unwrap(api.GET("/reviews")),
  });
  const open = data?.reviews.filter((review) => !review.is_done) ?? [];
  const done = data?.reviews.filter((review) => review.is_done) ?? [];
  return (
    <>
      <PageHead title="Projects to judge" />
      {isPending && <Loading />}
      <Problem error={error} title="Your list did not load" />
      {data !== undefined && open.length === 0 && (
        <p>Nothing waits for you. You get an email when an organizer assigns you a project.</p>
      )}
      <List reviews={open} />
      {done.length > 0 && (
        <details className="mt-10">
          <summary className="cursor-pointer text-lg font-bold">Done ({done.length})</summary>
          <List reviews={done} />
        </details>
      )}
    </>
  );
}

function List({ reviews }: { reviews: readonly Queued[] }) {
  return (
    <ul className="divide-y-2 divide-field-strong">
      {reviews.map((review) => (
        <li key={review.job_id} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 py-4">
          <Link
            href={`/reviews/${review.job_id}`}
            className="text-lg font-bold break-words underline"
          >
            {review.title}
          </Link>
          <State>{KINDS[review.kind]}</State>
          <p className="w-full text-quiet">
            {review.hackathon}, assigned on {moment(review.assigned_at)}
          </p>
        </li>
      ))}
    </ul>
  );
}
