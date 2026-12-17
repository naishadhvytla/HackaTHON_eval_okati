"use client";

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { useAccount } from "@/auth/session";
import { Loading, PageHead } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/ui/confirm";
import { Choice, Field } from "@/components/ui/field";
import { Notice, Problem } from "@/components/ui/notice";
import { ROLE_NAMES } from "@/lib/words";

type Person = Schema["AccountView"];
type Role = Schema["Role"];

const ROLES = Object.keys(ROLE_NAMES) as Role[];

export function People() {
  const queries = useQueryClient();
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState<{ text: string; role: Role | null; page: number }>({
    text: "",
    role: null,
    page: 1,
  });
  const [message, setMessage] = useState<string | null>(null);
  const people = useQuery({
    queryKey: ["people", search],
    queryFn: () => unwrap(api.POST("/admin/users/search", { body: search })),
    placeholderData: keepPreviousData,
  });

  function find(event: FormEvent) {
    event.preventDefault();
    setSearch({ ...search, text: typed, page: 1 });
  }

  async function refresh(done: string) {
    setMessage(done);
    await queries.invalidateQueries({ queryKey: ["people"] });
    await queries.invalidateQueries({ queryKey: ["account"] });
  }

  return (
    <>
      <PageHead title="People">
        <p className="max-w-prose">
          Everyone who registers is a student. Here you give the roles of organizer, judge and
          administrator. Every change is recorded.
        </p>
      </PageHead>
      <form onSubmit={find} className="mb-6 grid items-end gap-4 sm:grid-cols-[1fr_14rem_auto]">
        <Field
          label="Name or email address"
          type="search"
          maxLength={100}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
        <Choice
          label="Role"
          value={search.role ?? ""}
          onChange={(event) =>
            setSearch({ ...search, role: (event.target.value || null) as Role | null, page: 1 })
          }
        >
          <option value="">Everyone</option>
          {ROLES.map((role) => (
            <option key={role} value={role}>
              {ROLE_NAMES[role]}
            </option>
          ))}
        </Choice>
        <Button type="submit">Search</Button>
      </form>
      {message !== null && <Notice kind="good" isNews key={message}>{message}</Notice>}
      {people.isPending && <Loading />}
      <Problem error={people.error} title="The list did not load" />
      {people.data?.people.length === 0 && <p>Nobody matches this search.</p>}
      <ul className="divide-y-2 divide-field-strong">
        {people.data?.people.map((person) => (
          <PersonRow key={person.id} person={person} onChange={refresh} />
        ))}
      </ul>
      {(search.page > 1 || people.data?.has_more) && (
        <div className="mt-4 flex gap-3">
          <Button
            look="plain"
            disabled={search.page === 1}
            onClick={() => setSearch({ ...search, page: search.page - 1 })}
          >
            Previous
          </Button>
          <Button
            look="plain"
            disabled={!people.data?.has_more}
            onClick={() => setSearch({ ...search, page: search.page + 1 })}
          >
            Next
          </Button>
        </div>
      )}
    </>
  );
}

interface PersonRowProps {
  person: Person;
  onChange: (message: string) => Promise<void>;
}

function PersonRow({ person, onChange }: PersonRowProps) {
  const { data: me } = useAccount();

  async function setRole(role: Role, isGranted: boolean) {
    const options = { params: { path: { user_id: person.id, role } } };
    await unwrap(
      isGranted
        ? api.PUT("/admin/users/{user_id}/roles/{role}", options)
        : api.DELETE("/admin/users/{user_id}/roles/{role}", options),
    );
    await onChange(
      isGranted
        ? `${person.display_name} has this role now: ${ROLE_NAMES[role]}.`
        : `${person.display_name} no longer has this role: ${ROLE_NAMES[role]}.`,
    );
  }

  async function remove() {
    const { is_deleted: isDeleted } = await unwrap(
      api.DELETE("/admin/users/{user_id}", { params: { path: { user_id: person.id } } }),
    );
    await onChange(
      isDeleted
        ? "The account is deleted."
        : "The account is anonymous now. What it has decided or submitted stays, without a name.",
    );
  }

  return (
    <li className="flex flex-col gap-2 py-5">
      <div>
        <h2 className="font-bold break-words">
          {person.display_name}
          {person.id === me?.id && " (you)"}
        </h2>
        <p className="text-sm break-all text-quiet">
          {person.email}
          {person.college !== null && `, ${person.college}`}
        </p>
        <p>
          {person.roles.length === 0
            ? "No role"
            : ROLES.filter((role) => person.roles.includes(role))
                .map((role) => ROLE_NAMES[role])
                .join(", ")}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        {ROLES.map((role) => {
          const hasRole = person.roles.includes(role);
          const name = ROLE_NAMES[role];
          const label = hasRole ? `Take away: ${name}` : `Make ${name.toLowerCase()}`;
          return (
            <Confirm
              key={role}
              action={label}
              about={`for ${person.display_name}`}
              busy="Saving…"
              title={
                hasRole
                  ? `Take the role of ${name.toLowerCase()} from ${person.display_name}?`
                  : `Give ${person.display_name} the role of ${name.toLowerCase()}?`
              }
              look="plain"
              onConfirm={() => setRole(role, !hasRole)}
            >
              <p>It counts at once.</p>
            </Confirm>
          );
        })}
        <Confirm
          action="Delete the account"
          about={`of ${person.display_name}`}
          busy="Deleting…"
          title={`Delete the account of ${person.display_name}?`}
          look="danger"
          onConfirm={remove}
        >
          <p>
            This cannot be undone. If the account has a history, such as a team or a decision, it
            becomes anonymous instead. The login at Supabase has to be deleted there.
          </p>
        </Confirm>
      </div>
    </li>
  );
}
