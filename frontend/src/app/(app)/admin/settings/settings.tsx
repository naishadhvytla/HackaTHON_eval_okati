"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, type Schema } from "@/api/client";
import { problemFrom, unwrap } from "@/api/problem";
import { Loading, PageHead } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Choice, Field, TextField } from "@/components/ui/field";
import { Notice, Problem } from "@/components/ui/notice";
import { moment } from "@/lib/dates";
import { useWork } from "@/lib/use-work";

import { Benchmarks } from "./benchmarks";

type Setting = Schema["SettingView"];

const WORDS: Record<Schema["Setting"], { title: string; text: string }> = {
  auto_finalization_enabled: {
    title: "Scoring without a judge",
    text: "If the two evaluators agree and no rule objects, their average becomes the score. This needs an accepted benchmark of the present models and prompt.",
  },
  criterion_gap_limit: {
    title: "Limit for one criterion",
    text: "A judge is needed if the evaluators are further apart on one criterion than this share of its marks. 0.40 means 40 percent.",
  },
  spot_check_share: {
    title: "Size of the spot check",
    text: "This share of the results without a judge is chosen at random, and a judge checks it. 0.10 means 10 percent.",
  },
  llm_max_attempts: {
    title: "Tries for each evaluator",
    text: "How often an evaluator is asked if it does not answer. At most 3. A complete answer is never asked for again.",
  },
  quote_check_enabled: {
    title: "Check quotations",
    text: "If an evaluator quotes words that are not in the evidence it names, a judge decides.",
  },
  weak_evidence_check_enabled: {
    title: "Too little evidence",
    text: "If an evaluator finds too little evidence for a criterion worth 25 marks or more, a judge decides.",
  },
  cut_off_marks: {
    title: "Close to a limit",
    text: "If the average is within 2 marks of this limit, for example the pass mark, a judge decides. Write off to switch it off.",
  },
  advisor_enabled: {
    title: "A brief for the judge",
    text: "For projects that go to a judge, a third AI retells in short what each evaluator bases its view on. It cannot give marks, and it never sees a project with a suspected attack. Its cost counts towards the budget.",
  },
};

const SWITCHES: readonly Schema["Setting"][] = [
  "auto_finalization_enabled",
  "quote_check_enabled",
  "weak_evidence_check_enabled",
  "advisor_enabled",
];
/** They can only add work for judges, never take it away. */
const EXTRAS: readonly Schema["Setting"][] = [
  "quote_check_enabled",
  "weak_evidence_check_enabled",
  "cut_off_marks",
  "advisor_enabled",
];

const QUERY = {
  queryKey: ["settings"],
  queryFn: () => unwrap(api.GET("/admin/settings")),
};

export function Settings() {
  const { data, error, isPending } = useQuery(QUERY);
  return (
    <>
      <PageHead title="Settings">
        <p className="max-w-prose">
          A change counts from the next evaluation on, and is recorded with your reason. The limit of
          5 marks between the two totals is fixed.
        </p>
      </PageHead>
      {isPending && <Loading />}
      <Problem error={error} title="The settings did not load" />
      <div className="flex max-w-3xl flex-col gap-10">
        {data?.settings
          .filter(({ key }) => !EXTRAS.includes(key))
          .map((setting) => (
            <OneSetting key={`${setting.key} ${setting.value}`} setting={setting} />
          ))}
        <Benchmarks />
        {data !== undefined && (
          <div>
            <h2 className="text-xl font-bold">Extra checks</h2>
            <p className="max-w-prose">
              They can send more projects to a judge, or tell the judge more. They can never set or
              change a score.
            </p>
          </div>
        )}
        {data?.settings
          .filter(({ key }) => EXTRAS.includes(key))
          .map((setting) => (
            <OneSetting key={`${setting.key} ${setting.value}`} setting={setting} />
          ))}
      </div>
    </>
  );
}

function OneSetting({ setting }: { setting: Setting }) {
  const queries = useQueryClient();
  const [value, setValue] = useState(setting.value);
  const [reason, setReason] = useState("");
  const { isWorking, error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);
  const { title, text } = WORDS[setting.key];
  const isSwitch = SWITCHES.includes(setting.key);
  const hasChanged = value.trim() !== setting.value;

  function save(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await unwrap(
        api.PUT("/admin/settings/{key}", {
          params: { path: { key: setting.key } },
          body: { value: value.trim(), justification: reason },
        }),
      );
      await queries.invalidateQueries({ queryKey: QUERY.queryKey });
    });
  }

  return (
    <section aria-label={title}>
      <h2 className="text-lg font-bold">{title}</h2>
      <p className="mb-3 max-w-prose">{text}</p>
      {setting.in_effect !== setting.value && (
        <div className="mb-3">
          <Notice kind="alert">
            This is switched on but has no effect: there is no accepted benchmark of the present
            models. A judge decides about every project.
          </Notice>
        </div>
      )}
      <form onSubmit={save} className="flex flex-col gap-4">
        <div className="max-w-40">
          {isSwitch ? (
            <Choice
              label="Value"
              value={value}
              onChange={(event) => setValue(event.target.value)}
              error={problem?.messageFor("value")}
            >
              <option value="false">Off</option>
              <option value="true">On</option>
            </Choice>
          ) : (
            <Field
              label="Value"
              inputMode="decimal"
              value={value}
              onChange={(event) => setValue(event.target.value)}
              error={problem?.messageFor("value")}
            />
          )}
        </div>
        {hasChanged && (
          <TextField
            label="Reason for this change"
            hint="At least 30 characters. It is stored for good."
            rows={2}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            error={problem?.messageFor("justification")}
          />
        )}
        {problem !== null && problem.fields.length === 0 && <Problem error={problem} />}
        {hasChanged && (
          <div className="flex gap-3">
            <Button type="submit" busy={isWorking && "Saving…"}>
              Save this setting
            </Button>
            <Button look="plain" onClick={() => setValue(setting.value)}>
              Cancel
            </Button>
          </div>
        )}
      </form>
      {setting.changed_at !== null && (
        <p className="mt-2 text-sm text-quiet">
          Last changed on {moment(setting.changed_at)}: {setting.justification}
        </p>
      )}
    </section>
  );
}
