"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api } from "@/api/client";
import { problemFrom, unwrap } from "@/api/problem";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Problem } from "@/components/ui/notice";
import { announce } from "@/lib/announce";
import { useWork } from "@/lib/use-work";

export function SpotCheckForm({ jobId }: { jobId: string }) {
  const queries = useQueryClient();
  const [agrees, setAgrees] = useState<boolean | null>(null);
  const [note, setNote] = useState("");
  const { isWorking, error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);

  function send(event: FormEvent) {
    event.preventDefault();
    if (agrees === null) return;
    void run(async () => {
      const checked = await unwrap(
        api.POST("/reviews/{job_id}/spot-check", {
          params: { path: { job_id: jobId } },
          body: { agrees, note: agrees ? null : note },
        }),
      );
      announce("Your answer is saved.");
      queries.setQueryData(["reviews", jobId], checked);
      await queries.invalidateQueries({ queryKey: ["reviews"], exact: true });
    });
  }

  return (
    <form onSubmit={send} className="flex flex-col gap-4 rounded-lg bg-field p-5">
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-lg font-bold">Is this score right?</legend>
        {(
          [
            [true, "Yes, I agree with it"],
            [false, "No, it should be different"],
          ] as const
        ).map(([value, label]) => (
          <label key={label} className="flex items-center gap-3">
            <input
              type="radio"
              name="agrees"
              checked={agrees === value}
              onChange={() => setAgrees(value)}
              className="size-5 accent-ink"
            />
            {label}
          </label>
        ))}
      </fieldset>
      {agrees === false && (
        <TextField
          label="What is wrong, and which score would be right?"
          hint="At least 30 characters. The organizer answers it with a correction."
          value={note}
          onChange={(event) => setNote(event.target.value)}
          error={problem?.messageFor("note")}
        />
      )}
      {problem !== null && <Problem error={problem} />}
      <Button type="submit" disabled={agrees === null} busy={isWorking && "Sending…"}>
        Send my answer
      </Button>
    </form>
  );
}
