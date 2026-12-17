"use client";

import { useState, type FormEvent } from "react";

import type { Schema } from "@/api/client";
import { problemFrom } from "@/api/problem";
import { Button } from "@/components/ui/button";
import { Field, TextField } from "@/components/ui/field";
import { Notice, Problem } from "@/components/ui/notice";
import { changedTime, toField } from "@/lib/local-time";
import { useWork } from "@/lib/use-work";

type Details = Schema["HackathonDetails"];

interface HackathonFormProps {
  hackathon?: Schema["HackathonView"];
  action: string;
  /** After saving, while another page opens. */
  isLeaving?: boolean;
  onSave: (details: Details) => Promise<unknown>;
}

export function HackathonForm({ hackathon, action, isLeaving = false, onSave }: HackathonFormProps) {
  const [values, setValues] = useState({
    title: hackathon?.title ?? "",
    description: hackathon?.description ?? "",
    problem_statement: hackathon?.problem_statement ?? "",
    starts_at: toField(hackathon?.starts_at ?? null),
    submission_deadline: toField(hackathon?.submission_deadline ?? null),
    min_team_size: String(hackathon?.min_team_size ?? 1),
    max_team_size: String(hackathon?.max_team_size ?? 4),
    budget_cap: hackathon?.budget_cap ?? "",
  });
  const [saved, setSaved] = useState<typeof values | null>(null);
  const { isWorking, error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);
  const isClosed = hackathon !== undefined && !["DRAFT", "PUBLISHED"].includes(hackathon.state);

  async function save(event: FormEvent) {
    event.preventDefault();
    const isDone = await run(() =>
      onSave({
        ...values,
        starts_at: changedTime(values.starts_at, hackathon?.starts_at ?? null),
        submission_deadline: changedTime(
          values.submission_deadline,
          hackathon?.submission_deadline ?? null,
        ),
        min_team_size: Number(values.min_team_size),
        max_team_size: Number(values.max_team_size),
        budget_cap: values.budget_cap === "" ? null : values.budget_cap,
      }),
    );
    if (isDone) setSaved(values);
  }

  const field = (name: keyof typeof values) => ({
    value: values[name],
    error: problem?.messageFor(name),
    disabled: isClosed && name !== "budget_cap",
    onChange: (event: { target: { value: string } }) => {
      setValues({ ...values, [name]: event.target.value });
    },
  });

  return (
    <form onSubmit={save} noValidate className="flex max-w-3xl flex-col gap-6">
      {isClosed && <Notice>Submissions are closed, so only the budget can still change.</Notice>}
      <Field label="Title" maxLength={200} {...field("title")} />
      <TextField
        label="Description (optional)"
        hint="Anything teams should know, such as prizes and contacts"
        {...field("description")}
      />
      <TextField
        label="The task"
        hint="The evaluators read it too. It is fixed once a team has submitted."
        rows={7}
        {...field("problem_statement")}
      />
      <div className="grid gap-6 sm:grid-cols-2">
        <Field label="Start" type="datetime-local" {...field("starts_at")} />
        <Field
          label="Deadline"
          hint="In your own timezone. Nothing is accepted afterwards."
          type="datetime-local"
          {...field("submission_deadline")}
        />
        <Field label="Smallest team" type="number" min={1} max={50} {...field("min_team_size")} />
        <Field label="Largest team" type="number" min={1} max={50} {...field("max_team_size")} />
      </div>
      <Field
        label="Budget for the AI services in US dollars (optional)"
        hint="When it is used up, judges decide about the rest. Only you see it."
        inputMode="decimal"
        className="sm:max-w-60"
        {...field("budget_cap")}
      />
      {problem !== null && <Problem error={problem} />}
      {saved === values && (
        <Notice kind="good" isNews>
          Saved.
        </Notice>
      )}
      <div>
        <Button type="submit" busy={(isWorking || isLeaving) && "Saving…"}>
          {action}
        </Button>
      </div>
    </form>
  );
}
