"use client";

import { useQuery } from "@tanstack/react-query";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { announce } from "@/lib/announce";
import { reasonInWords } from "@/lib/reasons";
import { useWork } from "@/lib/use-work";
import { SUBMISSION_STATES } from "@/lib/words";

import { NotLoaded } from "./page";
import { Button } from "./ui/button";
import { Problem } from "./ui/notice";

type Report = Schema["ReportView"];
type Model = Schema["ModelView"];

/** The groups beyond the rule's limit of 5.00. The server never mixes both in one group. */
const BEYOND = ["over 5 to 10", "over 10"];
const HEAD = "py-2 pr-4 text-left font-semibold";

/** How the evaluation of a hackathon went (FR-17). */
export function HackathonReport({ id }: { id: string }) {
  const query = useQuery({
    queryKey: ["hackathon", id, "report"],
    queryFn: () =>
      unwrap(
        api.GET("/hackathons/{hackathon_id}/report", { params: { path: { hackathon_id: id } } }),
      ),
  });
  const { data } = query;
  if (data === undefined) return <NotLoaded query={query} title="The report did not load" />;
  return (
    <div className="flex flex-col gap-12">
      <Export id={id} />
      {data.evaluated === 0 ? (
        <p>No project is evaluated yet, so there is nothing to report.</p>
      ) : (
        <>
          <Results report={data} />
          <Distances report={data} />
          <Reasons report={data} />
          <Models models={data.models} recordedCost={data.recorded_cost} />
        </>
      )}
      <States states={data.states} />
    </div>
  );
}

function Export({ id }: { id: string }) {
  const { isWorking, error, run } = useWork();

  const download = () =>
    run(async () => {
      const file = await unwrap(
        api.GET("/hackathons/{hackathon_id}/report.csv", {
          params: { path: { hackathon_id: id } },
          // As bytes. As text, the mark would be lost by which Excel knows the encoding.
          parseAs: "blob",
        }),
      );
      const address = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = address;
      link.download = "hackathon-report.csv";
      link.click();
      URL.revokeObjectURL(address);
      announce("The table is downloaded.");
    });

  return (
    <div className="flex flex-col items-start gap-3">
      <Button onClick={download} busy={isWorking && "Preparing the table…"}>
        Download as a table (CSV)
      </Button>
      <p className="text-sm text-quiet">
        It has one line for each project with names and scores. Every download is recorded.
      </p>
      <Problem error={error} />
    </div>
  );
}

function Results({ report }: { report: Report }) {
  const facts: [string, string | number][] = [
    ["Projects evaluated", report.evaluated],
    ["Scored by the rule", report.auto_finalized],
    ["Sent to a judge", `${report.to_judge} (${report.escalation_percent}%)`],
    ["With a judge assigned", `${report.reviews_assigned} of ${report.to_judge}`],
    ["Decided by a judge", `${report.reviews_decided} of ${report.to_judge}`],
    ["Spot checks answered", `${report.spot_checks_answered} of ${report.spot_checks}`],
    ["Spot checks in which the judge disagreed", report.spot_checks_disagreed],
    ["Projects whose score was corrected", report.corrected],
  ];
  return (
    <section aria-labelledby="results">
      <h2 id="results" className="mb-3 text-lg font-bold">
        Results
      </h2>
      <dl className="grid max-w-prose grid-cols-[1fr_auto] gap-x-6 gap-y-1">
        {facts.map(([name, value]) => (
          <div key={name} className="contents">
            <dt>{name}</dt>
            <dd className="text-right font-bold">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Distances({ report }: { report: Report }) {
  const most = Math.max(...report.d_groups.map((group) => group.count), 1);
  return (
    <section aria-labelledby="distances">
      <h2 id="distances" className="mb-1 text-lg font-bold">
        How far the two evaluators were apart
      </h2>
      <p className="mb-3 max-w-prose">
        Up to 5 marks they agree. That shows that they are consistent, not that they are right.
      </p>
      <table className="w-full max-w-prose">
        <thead className="text-sm text-quiet">
          <tr>
            <th scope="col" className={HEAD}>
              Marks apart
            </th>
            <th scope="col" className="py-2 pr-4 text-right font-semibold">
              Projects
            </th>
            <td className="w-1/2" />
          </tr>
        </thead>
        <tbody>
          {report.d_groups.map(({ label, count }) => {
            const isBeyond = BEYOND.includes(label);
            return (
              <tr key={label} className={label === BEYOND[0] ? "border-t-2 border-ink" : ""}>
                <th scope="row" className="py-1.5 pr-4 text-left font-normal whitespace-nowrap">
                  {label}
                  {label === BEYOND[0] && (
                    <span className="block text-sm font-semibold">Always for a judge</span>
                  )}
                </th>
                <td className="py-1.5 pr-4 text-right font-bold">{count}</td>
                <td className="w-1/2 py-1.5">
                  <svg viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden className="h-4 w-full">
                    <rect
                      width={(count / most) * 100}
                      height="8"
                      className={isBeyond ? "fill-alert" : "fill-human"}
                    />
                  </svg>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {report.without_d > 0 && (
        <p className="mt-2 text-sm">
          {report.without_d} more {report.without_d === 1 ? "has" : "have"} no difference, because
          there were no two valid results.
        </p>
      )}
    </section>
  );
}

function Reasons({ report }: { report: Report }) {
  if (report.reasons.length === 0) return null;
  return (
    <section aria-labelledby="reasons">
      <h2 id="reasons" className="mb-1 text-lg font-bold">
        Why projects went to a judge
      </h2>
      <p className="mb-3">A project can have more than one reason.</p>
      <ul className="max-w-prose divide-y-2 divide-field">
        {report.reasons.map(({ label, count }) => (
          <li key={label} className="flex justify-between gap-6 py-2">
            <span>{reasonInWords(label)}</span>
            <strong>{count}</strong>
          </li>
        ))}
      </ul>
    </section>
  );
}

const thousands = new Intl.NumberFormat("en-GB");

function Models({ models, recordedCost }: { models: Model[]; recordedCost: string | null }) {
  const lines: [string, (model: Model) => string | number][] = [
    ["Evaluations", (one) => one.evaluations],
    ["Answers that passed all checks", (one) => one.valid],
    ["Answers that failed a check", (one) => one.invalid],
    ["No answer", (one) => failed(one)],
    ["Requests sent", (one) => one.attempts],
    ["Tokens read", (one) => thousands.format(one.prompt_tokens)],
    ["Tokens written", (one) => thousands.format(one.completion_tokens)],
    ["Requests without a known cost", (one) => one.attempts_without_tokens],
    ["Cost in US dollars at today's prices", (one) => one.cost ?? "unknown"],
  ];
  return (
    <section aria-labelledby="models">
      <h2 id="models" className="mb-3 text-lg font-bold">
        The two evaluators
      </h2>
      <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label="Evaluators">
        <table className="w-full min-w-md">
          <thead className="border-b-2 border-line">
            <tr>
              <td />
              {models.map((one) => (
                <th key={`${one.evaluator} ${one.model}`} scope="col" className={HEAD}>
                  {one.evaluator}: {one.model}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y-2 divide-field">
            {lines.map(([name, value]) => (
              <tr key={name}>
                <th scope="row" className="py-2 pr-4 text-left font-normal">
                  {name}
                </th>
                {models.map((one) => (
                  <td key={`${one.evaluator} ${one.model}`} className="py-2 pr-4 font-bold">
                    {value(one)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-sm">
        Recorded cost of all evaluations: {recordedCost === null ? "unknown" : `${recordedCost} US dollars`}.
      </p>
    </section>
  );
}

function failed({ failed: count, failures }: Model): string {
  const kinds = Object.entries(failures).map(([kind, number]) => `${kind} ${number}`);
  return kinds.length === 0 ? String(count) : `${count} (${kinds.join(", ")})`;
}

function States({ states }: { states: Report["states"] }) {
  return (
    <section aria-labelledby="states">
      <h2 id="states" className="mb-3 text-lg font-bold">
        All projects by state
      </h2>
      {Object.keys(states).length === 0 && <p>No team has formed yet.</p>}
      <dl className="grid max-w-prose grid-cols-[1fr_auto] gap-x-6 gap-y-1">
        {(Object.entries(states) as [Schema["SubmissionState"], number][]).map(([state, count]) => (
          <div key={state} className="contents">
            <dt>{SUBMISSION_STATES[state]}</dt>
            <dd className="text-right font-bold">{count}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
