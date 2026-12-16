"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { api } from "@/api/client";
import { unwrap } from "@/api/problem";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Problem } from "@/components/ui/notice";
import { useWork } from "@/lib/use-work";

export function JoinTeam() {
  const router = useRouter();
  const queries = useQueryClient();
  const [code, setCode] = useState("");
  const { isWorking, error, run } = useWork();

  function join(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const team = await unwrap(api.POST("/teams/join", { body: { code } }));
      await queries.invalidateQueries({ queryKey: ["hackathon", team.hackathon_id] });
      router.push(`/hackathons/${team.hackathon_id}`);
    });
  }

  return (
    <section aria-labelledby="join" className="self-start rounded-lg bg-field p-5">
      <h2 id="join" className="mb-3 text-lg font-bold">
        Join a team
      </h2>
      <form onSubmit={join} className="flex flex-col gap-4">
        <Field
          label="Code of the team"
          hint="Ten letters and digits. Someone in the team sees it on the page of the hackathon."
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          maxLength={40}
          required
          value={code}
          onChange={(event) => setCode(event.target.value)}
        />
        <Problem error={error} />
        <Button type="submit" busy={isWorking && "Joining…"}>
          Join this team
        </Button>
      </form>
    </section>
  );
}
