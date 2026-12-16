"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { Loading, PageHead } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Problem } from "@/components/ui/notice";
import { moment } from "@/lib/dates";

import { CheckLog } from "./check-log";

type Event = Schema["EventView"];

export function AuditLog() {
  const [typed, setTyped] = useState({ action: "", entity_id: "" });
  const [filter, setFilter] = useState(typed);
  const log = useInfiniteQuery({
    queryKey: ["log", filter],
    initialPageParam: null as number | null,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/admin/audit", {
          params: {
            query: {
              action: filter.action || null,
              entity_id: filter.entity_id || null,
              before: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_before,
  });
  const events = log.data?.pages.flatMap((page) => page.events) ?? [];

  function search(event: FormEvent) {
    event.preventDefault();
    setFilter({ action: typed.action.trim(), entity_id: typed.entity_id.trim() });
  }

  return (
    <>
      <PageHead title="Audit log">
        <p className="max-w-prose">
          Everything that matters for a score is recorded here and can never be changed. It has IDs
          and no names.
        </p>
      </PageHead>
      <CheckLog />
      <form onSubmit={search} className="my-8 grid items-end gap-4 md:grid-cols-[1fr_1.5fr_auto]">
        <Field
          label="Action"
          hint="For example review.finalized"
          maxLength={100}
          value={typed.action}
          onChange={(event) => setTyped({ ...typed, action: event.target.value })}
        />
        <Field
          label="ID of a project, person or hackathon"
          hint="It is part of the address of its page."
          maxLength={100}
          value={typed.entity_id}
          onChange={(event) => setTyped({ ...typed, entity_id: event.target.value })}
        />
        <Button type="submit">Search</Button>
      </form>
      {log.isPending && <Loading />}
      <Problem error={log.error} title="The log did not load" />
      {log.data !== undefined && events.length === 0 && <p>No entry matches this search.</p>}
      <ol className="divide-y-2 divide-field">
        {events.map((event) => (
          <Entry key={event.sequence} event={event} />
        ))}
      </ol>
      {log.hasNextPage && (
        <div className="mt-4">
          <Button
            look="plain"
            busy={log.isFetchingNextPage && "Loading…"}
            onClick={() => log.fetchNextPage()}
          >
            Show older entries
          </Button>
        </div>
      )}
    </>
  );
}

function Entry({ event }: { event: Event }) {
  if (!event.is_readable) {
    return (
      <li className="py-3 font-bold text-alert">
        Entry {event.sequence} was destroyed. Check the log.
      </li>
    );
  }
  return (
    <li className="py-3">
      <p>
        <span className="text-quiet">{event.sequence}</span> <strong>{event.action}</strong>{" "}
        {event.occurred_at != null && <span className="text-quiet">{moment(event.occurred_at)}</span>}
      </p>
      <p className="text-sm break-all">
        By {event.actor_id ?? "the system"} ({event.actor_role}), about {event.entity_type}{" "}
        {event.entity_id}
      </p>
      <details className="text-sm">
        <summary className="cursor-pointer">Details</summary>
        <pre tabIndex={0} className="mt-1 overflow-x-auto rounded-md bg-field p-3 text-xs">
          {JSON.stringify(event.details, null, 2)}
        </pre>
      </details>
    </li>
  );
}
