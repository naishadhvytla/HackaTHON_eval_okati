"use client";

import { useState } from "react";

import { api, type Schema } from "@/api/client";
import { problemFrom, unwrap } from "@/api/problem";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/ui/confirm";
import { Field, TextField } from "@/components/ui/field";
import { Notice, Problem } from "@/components/ui/notice";
import { isNumber, isSame, sum } from "@/lib/decimal";
import { useWork } from "@/lib/use-work";

type Rubric = Schema["RubricView"];
type Criterion = Schema["CriterionDetails-Output"];
type Keyed = Criterion & { key: number };

const FULL = "100";
let lastKey = 0;
const keyed = (criterion: Criterion): Keyed => ({ ...criterion, key: (lastKey += 1) });

/** The next free ID: C1, C2 and so on. The evaluators answer with these. */
function freeId(criteria: readonly Criterion[]): string {
  const used = new Set(criteria.map((criterion) => criterion.criterion_id));
  let number = criteria.length + 1;
  while (used.has(`C${number}`)) number += 1;
  return `C${number}`;
}

interface RubricBuilderProps {
  hackathonId: string;
  /** What the page starts with: the draft, or the approved version as a copy. */
  start: Rubric | undefined;
  draft: Rubric | undefined;
  onChange: () => Promise<void>;
  onApproved: () => Promise<void>;
}

export function RubricBuilder(props: RubricBuilderProps) {
  const { hackathonId, start, draft, onChange, onApproved } = props;
  const [criteria, setCriteria] = useState<Keyed[]>(() => (start?.criteria ?? []).map(keyed));
  // What the server has: the version with its fingerprint, and the criteria it was made from.
  const [saved, setSaved] = useState(draft);
  const [savedCriteria, setSavedCriteria] = useState(draft === undefined ? null : criteria);
  const [hasSaved, setHasSaved] = useState(false);
  const isSaved = criteria === savedCriteria;
  const { isWorking, error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);

  const marks = criteria.map((criterion) => criterion.max_marks);
  const total = marks.every(isNumber) ? sum(marks) : null;
  const isFull = total !== null && isSame(total, FULL);

  function edit(key: number, part: Partial<Criterion>) {
    setCriteria(criteria.map((one) => (one.key === key ? { ...one, ...part } : one)));
  }

  function add() {
    const empty = { criterion_id: freeId(criteria), name: "", description: "", max_marks: "", bands: [] };
    setCriteria([...criteria, keyed(empty)]);
  }

  async function save() {
    const isDone = await run(async () => {
      const stored = await unwrap(
        api.PUT("/hackathons/{hackathon_id}/rubrics/draft", {
          params: { path: { hackathon_id: hackathonId } },
          body: {
            criteria: criteria.map(({ criterion_id, name, description, max_marks, bands }) => ({
              criterion_id,
              name,
              description,
              max_marks,
              bands,
            })),
          },
        }),
      );
      setSaved(stored);
      // Only what was sent is saved, not what was typed meanwhile.
      setSavedCriteria(criteria);
      await onChange();
    });
    setHasSaved(isDone);
  }

  async function approve() {
    if (saved?.fingerprint == null) return;
    await unwrap(
      api.POST("/hackathons/{hackathon_id}/rubrics/{rubric_id}/approve", {
        params: { path: { hackathon_id: hackathonId, rubric_id: saved.id } },
        // The server refuses if this is not exactly what was on this screen.
        body: { fingerprint: saved.fingerprint },
      }),
    );
    await onApproved();
  }

  return (
    <section aria-labelledby="draft" className="flex max-w-3xl flex-col gap-6">
      <div>
        <h2 id="draft" className="text-lg font-bold">
          {draft === undefined ? "New version" : `Draft of version ${draft.version}`}
        </h2>
        <p>The marks of all criteria must add up to exactly 100.</p>
      </div>
      <div className="flex flex-col gap-4">
        {criteria.map((criterion, index) => {
          const at = (name: string) => problem?.messageFor(`criteria.${index}.${name}`);
          return (
            <div
              key={criterion.key}
              role="group"
              aria-label={`Criterion ${index + 1}`}
              className="flex flex-col gap-4 rounded-lg bg-field p-5"
            >
              <div className="grid gap-4 sm:grid-cols-[1fr_7rem_7rem]">
                <Field
                  label="Criterion"
                  maxLength={200}
                  value={criterion.name}
                  error={at("name")}
                  onChange={(event) => edit(criterion.key, { name: event.target.value })}
                />
                <Field
                  label="Marks"
                  inputMode="decimal"
                  value={criterion.max_marks}
                  error={at("max_marks")}
                  onChange={(event) => edit(criterion.key, { max_marks: event.target.value.trim() })}
                />
                <Field
                  label="Short ID"
                  maxLength={32}
                  value={criterion.criterion_id}
                  error={at("criterion_id")}
                  onChange={(event) => edit(criterion.key, { criterion_id: event.target.value })}
                />
              </div>
              <TextField
                label="What counts (optional)"
                rows={2}
                value={criterion.description}
                error={at("description")}
                onChange={(event) => edit(criterion.key, { description: event.target.value })}
              />
              <Bands
                bands={criterion.bands}
                messageFor={(band, name) => at(`bands.${band}.${name}`)}
                onChange={(bands) => edit(criterion.key, { bands })}
              />
              <div>
                <Button
                  look="plain"
                  onClick={() => setCriteria(criteria.filter((one) => one.key !== criterion.key))}
                >
                  Remove this criterion
                  <span className="sr-only">: {criterion.name || `number ${index + 1}`}</span>
                </Button>
              </div>
            </div>
          );
        })}
      </div>
      <div>
        <Button look="plain" onClick={add}>
          Add a criterion
        </Button>
      </div>
      <p aria-live="polite" className="text-lg">
        Total: <strong>{total ?? "some marks are missing or are not numbers"}</strong>
        {total !== null && !isFull && " of 100"}
      </p>
      {problem !== null && <Problem error={problem} />}
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={save} busy={isWorking && "Saving…"}>
          Save the draft
        </Button>
        <Confirm
          action="Approve this version"
          busy="Approving…"
          title="Approve this rubric?"
          look="plain"
          disabled={!isSaved || !isFull || saved === undefined}
          onConfirm={approve}
        >
          <p>
            It can never change again, and teams can see it. It replaces the version that was
            approved before, until the evaluation starts.
          </p>
        </Confirm>
      </div>
      {isSaved && hasSaved && (
        <Notice kind="good" isNews>
          The draft is saved.
        </Notice>
      )}
      {isFull && !isSaved && <Notice>Save the draft before you approve it.</Notice>}
    </section>
  );
}

interface BandsProps {
  bands: Criterion["bands"];
  messageFor: (band: number, name: string) => string | undefined;
  onChange: (bands: Criterion["bands"]) => void;
}

/** Descriptions of good and weak work, which make scores more even. */
function Bands({ bands, messageFor, onChange }: BandsProps) {
  const edit = (index: number, part: Partial<Criterion["bands"][number]>) =>
    onChange(bands.map((band, at) => (at === index ? { ...band, ...part } : band)));
  return (
    <details open={bands.length > 0}>
      <summary className="cursor-pointer font-semibold">
        Levels, such as strong and weak ({bands.length})
      </summary>
      <div className="mt-3 flex flex-col gap-3">
        {bands.map((band, index) => (
          <div
            key={index}
            role="group"
            aria-label={`Level ${index + 1}`}
            className="grid gap-3 sm:grid-cols-[10rem_1fr_auto] sm:items-end"
          >
            <Field
              label="Level"
              value={band.label}
              error={messageFor(index, "label")}
              onChange={(event) => edit(index, { label: event.target.value })}
            />
            <Field
              label="How such work looks"
              value={band.description}
              error={messageFor(index, "description")}
              onChange={(event) => edit(index, { description: event.target.value })}
            />
            <Button look="plain" onClick={() => onChange(bands.filter((_, at) => at !== index))}>
              Remove{" "}
                <span className="sr-only">level {band.label || index + 1}</span>
            </Button>
          </div>
        ))}
        <div>
          <Button look="text" onClick={() => onChange([...bands, { label: "", description: "" }])}>
            Add a level
          </Button>
        </div>
      </div>
    </details>
  );
}
