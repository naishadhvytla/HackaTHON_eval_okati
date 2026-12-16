"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { api } from "@/api/client";
import { unwrap } from "@/api/problem";
import { Loading, PageHead, State } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Problem } from "@/components/ui/notice";
import { moment, timeLeft } from "@/lib/dates";
import { HACKATHON_STATES } from "@/lib/words";

import { JoinTeam } from "./join-team";

export function HackathonList() {
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["hackathons", "open", page],
    queryFn: () => unwrap(api.GET("/hackathons", { params: { query: { page } } })),
  });

  return (
    <div className="grid gap-12 lg:grid-cols-[1fr_20rem]">
      <div>
        <PageHead title="Hackathons" />
        {list.isPending && <Loading />}
        <Problem error={list.error} title="The list did not load" />
        {list.data?.hackathons.length === 0 && (
          <p>No hackathon is open at the moment. Come back when one is announced.</p>
        )}
        <ul className="divide-y-2 divide-field-strong">
          {list.data?.hackathons.map((hackathon) => {
            const left =
              hackathon.state === "PUBLISHED" && hackathon.submission_deadline !== null
                ? timeLeft(hackathon.submission_deadline, new Date())
                : null;
            return (
              <li key={hackathon.id} className="py-5">
                <h2 className="text-lg font-bold">
                  <Link href={`/hackathons/${hackathon.id}`} className="underline">
                    {hackathon.title}
                  </Link>{" "}
                  <State>{HACKATHON_STATES[hackathon.state]}</State>
                </h2>
                {hackathon.submission_deadline !== null && (
                  <p className="text-quiet">
                    Submit by {moment(hackathon.submission_deadline)}
                    {left !== null && `, ${left} left`}
                  </p>
                )}
              </li>
            );
          })}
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
      </div>
      <JoinTeam />
    </div>
  );
}
