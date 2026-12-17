"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, type Schema } from "@/api/client";
import { judgesQuery } from "@/api/organize";
import { unwrap } from "@/api/problem";
import { NotLoaded } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Choice } from "@/components/ui/field";
import { Problem } from "@/components/ui/notice";
import { announce } from "@/lib/announce";
import { useWork } from "@/lib/use-work";

interface AssignJudgeProps {
  hackathonId: string;
  row: Schema["SubmissionRow"];
}

export function AssignJudge({ hackathonId, row }: AssignJudgeProps) {
  const [isOpen, setIsOpen] = useState(false);
  return (
    <>
      <Button look="text" onClick={() => setIsOpen(true)}>
        {row.judge === null ? "Assign a judge" : "Change"}
        {" "}
                <span className="sr-only">for {row.team}</span>
      </Button>
      <Dialog title={`Judge for ${row.team}`} isOpen={isOpen} onClose={() => setIsOpen(false)}>
        <ChooseJudge hackathonId={hackathonId} row={row} onDone={() => setIsOpen(false)} />
      </Dialog>
    </>
  );
}

function ChooseJudge({ hackathonId, row, onDone }: AssignJudgeProps & { onDone: () => void }) {
  const queries = useQueryClient();
  const judges = useQuery(judgesQuery(hackathonId));
  const [chosen, setChosen] = useState("");
  const { isWorking, error, run } = useWork();

  async function assign(event: FormEvent) {
    event.preventDefault();
    const isDone = await run(async () => {
      await unwrap(
        api.PUT("/submissions/{submission_id}/judge", {
          params: { path: { submission_id: row.id } },
          body: { judge_id: chosen },
        }),
      );
      await queries.invalidateQueries({ queryKey: ["hackathon", hackathonId, "submissions"] });
    });
    if (isDone) {
      announce(`The judge for ${row.team} is assigned.`);
      onDone();
    }
  }

  if (judges.data === undefined) return <NotLoaded query={judges} />;
  if (judges.data.judges.length === 0) {
    return <p>Nobody has the role of a judge yet. An administrator can give it.</p>;
  }
  return (
    <form onSubmit={assign} className="flex flex-col gap-4">
      <Choice
        label="Judge"
        hint="The judge gets an email. People who take part in this hackathon cannot judge it."
        required
        value={chosen}
        onChange={(event) => setChosen(event.target.value)}
      >
        <option value="">Choose a judge</option>
        {judges.data.judges.map((judge) => (
          <option key={judge.id} value={judge.id} disabled={judge.takes_part}>
            {judge.name}
            {judge.takes_part ? " (takes part)" : ""}
          </option>
        ))}
      </Choice>
      <Problem error={error} />
      <div className="flex gap-3">
        <Button type="submit" disabled={chosen === ""} busy={isWorking && "Assigning…"}>
          Assign this judge
        </Button>
        <Button look="plain" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
