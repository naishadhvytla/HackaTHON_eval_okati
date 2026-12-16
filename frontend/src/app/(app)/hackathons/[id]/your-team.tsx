"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { projectQuery, teamQuery } from "@/api/queries";
import { Loading, State } from "@/components/page";
import { Button, ButtonLink } from "@/components/ui/button";
import { Confirm } from "@/components/ui/confirm";
import { Field } from "@/components/ui/field";
import { Problem } from "@/components/ui/notice";
import { useWork } from "@/lib/use-work";
import { SUBMISSION_STATES } from "@/lib/words";

interface YourTeamProps {
  hackathon: Schema["HackathonView"];
  isOpen: boolean;
}

export function YourTeam({ hackathon, isOpen }: YourTeamProps) {
  const team = useQuery(teamQuery(hackathon.id));
  return (
    <section aria-labelledby="team" className="flex flex-col gap-4 self-start rounded-lg bg-field p-5">
      <h2 id="team" className="text-lg font-bold">
        Your team
      </h2>
      {team.isPending && <Loading />}
      <Problem error={team.error} />
      {team.data === null &&
        (isOpen ? (
          <NewTeam hackathonId={hackathon.id} />
        ) : (
          <p>You are not in a team, and new teams are not possible any more.</p>
        ))}
      {team.data && <Team team={team.data} hackathon={hackathon} isOpen={isOpen} />}
    </section>
  );
}

function NewTeam({ hackathonId }: { hackathonId: string }) {
  const queries = useQueryClient();
  const [name, setName] = useState("");
  const { isWorking, error, run } = useWork();

  function form(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await unwrap(
        api.POST("/hackathons/{hackathon_id}/team", {
          params: { path: { hackathon_id: hackathonId } },
          body: { name },
        }),
      );
      await queries.invalidateQueries({ queryKey: teamQuery(hackathonId).queryKey });
    });
  }

  return (
    <form onSubmit={form} className="flex flex-col gap-4">
      <p>Form a team of your own, or join one with its code on the page with all hackathons.</p>
      <Field
        label="Name of the team"
        maxLength={200}
        required
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <Problem error={error} />
      <Button type="submit" busy={isWorking && "Forming the team…"}>
        Form this team
      </Button>
    </form>
  );
}

function Team({ team, hackathon, isOpen }: YourTeamProps & { team: Schema["TeamView"] }) {
  const queries = useQueryClient();
  const project = useQuery(projectQuery(team.submission_id));
  const isDraft = project.data?.state === "DRAFT";
  const { min_team_size: least, max_team_size: most } = hackathon;

  async function leave() {
    await unwrap(
      api.DELETE("/hackathons/{hackathon_id}/team/me", {
        params: { path: { hackathon_id: hackathon.id } },
      }),
    );
    queries.setQueryData(teamQuery(hackathon.id).queryKey, null);
  }

  return (
    <>
      <p className="text-lg font-semibold break-words">{team.name}</p>
      <ul>
        {team.members.map((member) => (
          <li key={member.id}>{member.name}</li>
        ))}
      </ul>
      {team.members.length < least && (
        <p className="font-semibold">This team needs at least {least} people to submit.</p>
      )}
      {isOpen && isDraft && team.members.length < most && (
        <p>
          Others join with this code:{" "}
          <strong className="text-lg tracking-wider select-all">{team.join_code}</strong>
        </p>
      )}
      <Problem error={project.error} />
      {project.data && (
        <div className="flex flex-wrap items-center gap-3">
          <ButtonLink href={`/projects/${team.submission_id}`}>
            {isOpen && isDraft ? "Work on the project" : "Open the project"}
          </ButtonLink>
          <State>{SUBMISSION_STATES[project.data.state]}</State>
        </div>
      )}
      {isOpen && isDraft && (
        <div>
          <Confirm
            action="Leave the team"
            busy="Leaving…"
            title={`Leave ${team.name}?`}
            look="plain"
            onConfirm={leave}
          >
            <p>
              {team.members.length === 1
                ? "You are the only one in this team, so it is deleted with everything you have written."
                : "You can come back with the code of the team."}
            </p>
          </Confirm>
        </div>
      )}
    </>
  );
}
