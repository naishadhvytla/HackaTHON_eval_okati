"use client";

import { useQuery } from "@tanstack/react-query";

import { hackathonQuery } from "@/api/queries";
import { HackathonReport } from "@/components/hackathon-report";
import { NotLoaded, PageHead } from "@/components/page";
import { HACKATHON_STATES } from "@/lib/words";

export function OneReport({ id }: { id: string }) {
  const query = useQuery(hackathonQuery(id));
  if (query.data === undefined) return <NotLoaded query={query} />;
  return (
    <>
      <PageHead title={query.data.title} part="Report" state={HACKATHON_STATES[query.data.state]} />
      <HackathonReport id={id} />
    </>
  );
}
