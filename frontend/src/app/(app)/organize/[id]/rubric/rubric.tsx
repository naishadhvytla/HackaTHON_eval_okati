"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import type { Schema } from "@/api/client";
import { hackathonQuery, rubricsQuery } from "@/api/queries";
import { Loading, State } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Problem } from "@/components/ui/notice";
import { moment } from "@/lib/dates";

import { RubricBuilder } from "./rubric-builder";

type Rubric = Schema["RubricView"];

const STATES: Record<Schema["RubricState"], string> = {
  DRAFT: "Draft",
  APPROVED: "Approved",
  SUPERSEDED: "Replaced",
};

export function RubricPage({ hackathonId }: { hackathonId: string }) {
  const queries = useQueryClient();
  const hackathon = useQuery(hackathonQuery(hackathonId));
  const rubrics = useQuery(rubricsQuery(hackathonId));
  const [isChanging, setIsChanging] = useState(false);
  if (rubrics.isPending || hackathon.data === undefined) return <Loading />;
  if (rubrics.error !== null) return <Problem error={rubrics.error} />;

  const versions = rubrics.data.rubrics;
  const draft = versions.find((rubric) => rubric.state === "DRAFT");
  const approved = versions.find((rubric) => rubric.state === "APPROVED");
  const isFixed = ["EVALUATION", "COMPLETED"].includes(hackathon.data.state);
  const refresh = async () => {
    await queries.invalidateQueries({ queryKey: rubricsQuery(hackathonId).queryKey });
  };

  return (
    <div className="flex flex-col gap-10">
      {!isFixed &&
        (draft !== undefined || approved === undefined || isChanging ? (
          <RubricBuilder
            key={draft?.id ?? "new"}
            hackathonId={hackathonId}
            start={draft ?? approved}
            draft={draft}
            onChange={refresh}
            onApproved={async () => {
              setIsChanging(false);
              await refresh();
            }}
          />
        ) : (
          <div className="flex flex-col items-start gap-3">
            <p className="max-w-prose">
              An approved version never changes. To change the criteria, write a new version. It
              counts once you approve it.
            </p>
            <Button look="plain" onClick={() => setIsChanging(true)}>
              Write a new version
            </Button>
          </div>
        ))}
      {isFixed && (
        <p className="max-w-prose">
          The evaluation has started, so the rubric is fixed: all teams are scored in the same way.
        </p>
      )}
      {versions
        .filter((rubric) => rubric.state !== "DRAFT")
        .map((rubric) => (
          <Version key={rubric.id} rubric={rubric} />
        ))}
    </div>
  );
}

function Version({ rubric }: { rubric: Rubric }) {
  return (
    <section aria-label={`Version ${rubric.version}`} className="max-w-3xl">
      <h2 className="text-lg font-bold">
        Version {rubric.version} <State>{STATES[rubric.state]}</State>
      </h2>
      {rubric.approved_at !== null && (
        <p className="text-sm text-quiet">Approved on {moment(rubric.approved_at)}</p>
      )}
      <ul className="mt-2 divide-y-2 divide-field">
        {rubric.criteria.map((criterion) => (
          <li key={criterion.criterion_id} className="flex gap-4 py-2">
            <div className="flex-1">
              <p className="font-semibold">
                {criterion.name} <span className="text-quiet">({criterion.criterion_id})</span>
              </p>
              <p className="text-sm whitespace-pre-wrap">{criterion.description}</p>
              {criterion.bands.length > 0 && (
                <ul className="mt-1 text-sm">
                  {criterion.bands.map((band) => (
                    <li key={band.label}>
                      <strong>{band.label}:</strong> {band.description}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <p className="font-bold">{criterion.max_marks}</p>
          </li>
        ))}
      </ul>
      <details className="mt-2 text-sm">
        <summary className="cursor-pointer">Fingerprint of this version</summary>
        <code className="break-all">{rubric.fingerprint}</code>
      </details>
    </section>
  );
}
