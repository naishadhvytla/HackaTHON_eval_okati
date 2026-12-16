"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { api } from "@/api/client";
import { unwrap } from "@/api/problem";
import { Loading, PageHead, State } from "@/components/page";
import { Button, ButtonLink } from "@/components/ui/button";
import { Problem } from "@/components/ui/notice";
import { moment } from "@/lib/dates";
import { HACKATHON_STATES } from "@/lib/words";

export function OwnHackathons() {
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["hackathons", "own", page],
    queryFn: () => unwrap(api.GET("/hackathons", { params: { query: { owned: true, page } } })),
  });
  return (
    <>
      <PageHead title="Your hackathons">
        <div>
          <ButtonLink href="/organize/new">New hackathon</ButtonLink>
        </div>
      </PageHead>
      {list.isPending && <Loading />}
      <Problem error={list.error} title="The list did not load" />
      {list.data?.hackathons.length === 0 && <p>You have not organized a hackathon yet.</p>}
      <ul className="divide-y-2 divide-field-strong">
        {list.data?.hackathons.map((hackathon) => (
          <li key={hackathon.id} className="py-4">
            <h2 className="text-lg font-bold">
              <Link href={`/organize/${hackathon.id}`} className="underline">
                {hackathon.title}
              </Link>{" "}
              <State>{HACKATHON_STATES[hackathon.state]}</State>
            </h2>
            <p className="text-quiet">
              {hackathon.submission_deadline === null
                ? "No deadline yet"
                : `Deadline: ${moment(hackathon.submission_deadline)}`}
            </p>
          </li>
        ))}
      </ul>
      {(page > 1 || list.data?.has_more) && (
        <div className="mt-4 flex gap-3">
          <Button look="plain" disabled={page === 1} onClick={() => setPage(page - 1)}>
            Newer
          </Button>
          <Button look="plain" disabled={!list.data?.has_more} onClick={() => setPage(page + 1)}>
            Older
          </Button>
        </div>
      )}
    </>
  );
}
