"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { api } from "@/api/client";
import { unwrap } from "@/api/problem";
import { NotLoaded, PageHead, State } from "@/components/page";
import { Button } from "@/components/ui/button";
import { HACKATHON_STATES } from "@/lib/words";

/** Administrators may see the report of every hackathon (FR-17). */
export function ReportList() {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["hackathons", "every", page],
    queryFn: () => unwrap(api.GET("/hackathons", { params: { query: { every: true, page } } })),
  });
  return (
    <>
      <PageHead title="Reports" />
      {query.data === undefined && <NotLoaded query={query} title="The list did not load" />}
      {query.data?.hackathons.length === 0 && <p>No hackathon is published yet.</p>}
      <ul className="divide-y-2 divide-field-strong">
        {query.data?.hackathons.map((hackathon) => (
          <li key={hackathon.id} className="py-4">
            <Link href={`/admin/reports/${hackathon.id}`} className="text-lg font-bold underline">
              {hackathon.title}
            </Link>{" "}
            <State>{HACKATHON_STATES[hackathon.state]}</State>
          </li>
        ))}
      </ul>
      {(page > 1 || query.data?.has_more) && (
        <div className="mt-4 flex gap-3">
          <Button look="plain" disabled={page === 1} onClick={() => setPage(page - 1)}>
            Newer
          </Button>
          <Button look="plain" disabled={!query.data?.has_more} onClick={() => setPage(page + 1)}>
            Older
          </Button>
        </div>
      )}
    </>
  );
}
