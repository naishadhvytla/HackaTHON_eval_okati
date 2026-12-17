"use client";

import { useState, type FormEvent } from "react";

import { api, type Schema } from "@/api/client";
import { problemFrom, unwrap } from "@/api/problem";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Notice, Problem } from "@/components/ui/notice";
import { useWork } from "@/lib/use-work";

type Checked = Schema["ChainView"];

/** Looks for any entry that was changed, removed or added later (TC-26). */
export function CheckLog() {
  const [anchor, setAnchor] = useState("");
  const [checked, setChecked] = useState<Checked | null>(null);
  const { isWorking, error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);

  function check(event: FormEvent) {
    event.preventDefault();
    setChecked(null);
    void run(async () => {
      const body = { anchor: anchor.trim() || null };
      setChecked(await unwrap(api.POST("/admin/audit/check", { body })));
    });
  }

  return (
    <section aria-labelledby="check" className="max-w-3xl rounded-lg bg-field p-5">
      <h2 id="check" className="mb-2 text-lg font-bold">
        Has anybody changed the log?
      </h2>
      <form onSubmit={check} className="flex flex-col gap-4">
        <Field
          label="Anchor of an earlier check (optional)"
          hint="Only with it can the check see whether the latest entries were cut off."
          spellCheck={false}
          value={anchor}
          onChange={(event) => setAnchor(event.target.value)}
          error={problem?.messageFor("anchor") && "An anchor looks like 120:3fa9… and is longer."}
        />
        {problem !== null && problem.fields.length === 0 && <Problem error={problem} />}
        <div>
          <Button type="submit" busy={isWorking && "Checking…"}>
            Check the log
          </Button>
        </div>
      </form>
      {checked !== null && <Answer checked={checked} />}
    </section>
  );
}

function Answer({ checked }: { checked: Checked }) {
  if (checked.is_intact) {
    return (
      <div className="mt-4">
        <Notice kind="good" isNews title={`All ${checked.checked} entries are as they were written.`}>
          <p>Keep this anchor somewhere else, for example in a document on your computer:</p>
          <p className="text-sm break-all select-all">{checked.anchor}</p>
        </Notice>
      </div>
    );
  }
  return (
    <div className="mt-4">
      <Notice kind="alert" isNews title="The log was changed.">
        <ul className="list-disc pl-5">
          {checked.first_bad_sequence !== null && (
            <li>Entry {checked.first_bad_sequence} is the first that does not fit.</li>
          )}
          {checked.matches_anchor === false && <li>It does not match the earlier anchor.</li>}
          {checked.jobs_without_event > 0 && (
            <li>{checked.jobs_without_event} finished evaluations have no entry.</li>
          )}
        </ul>
        <p>Do not release any results. Compare the database with a backup.</p>
      </Notice>
    </div>
  );
}
