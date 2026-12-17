"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { NotLoaded, State } from "@/components/page";
import { Confirm } from "@/components/ui/confirm";
import { TextField } from "@/components/ui/field";
import { moment } from "@/lib/dates";

import { metricsOf, percent, TARGETS } from "./metrics";

type Run = Schema["BenchmarkView"];

const MIN_REASON = 30;

/** Runs of scripts/gold_benchmark.py, and the decision about each (SRS section 12). */
export function Benchmarks() {
  const query = useQuery({
    queryKey: ["benchmarks"],
    queryFn: () => unwrap(api.GET("/admin/benchmarks")),
  });
  return (
    <section aria-labelledby="benchmarks">
      <h2 id="benchmarks" className="text-lg font-bold">
        Quality of the evaluators
      </h2>
      <p className="mb-4 max-w-prose">
        A benchmark compares the evaluators with the scores of experienced people. Without an
        accepted one, a judge decides about every project. It counts only for these two models and
        this prompt.
      </p>
      {query.data === undefined && <NotLoaded query={query} title="The benchmarks did not load" />}
      {query.data?.runs.length === 0 && (
        <p>There is no benchmark yet. How to run one is described in gold/README.md.</p>
      )}
      <div className="flex flex-col gap-8">
        {query.data?.runs.map((run) => (
          <OneRun key={run.id} run={run} />
        ))}
      </div>
    </section>
  );
}

function stateOf(run: Run): string {
  if (run.approval === null) return run.meets_all ? "Not accepted yet" : "Misses a target";
  if (!run.is_present) return "For other models or another prompt";
  return run.approval.is_exception ? "Exception approved" : "Accepted";
}

function OneRun({ run }: { run: Run }) {
  const metrics = metricsOf(run.metrics);
  return (
    <article aria-label={`Benchmark of ${moment(run.created_at)}`} className="rounded-lg bg-field p-5">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h3 className="font-bold">{moment(run.created_at)}</h3>
        <State>{stateOf(run)}</State>
      </div>
      <p className="mb-3 text-sm break-words">
        {run.model_a} and {run.model_b}, prompt {run.prompt_version}
      </p>
      {metrics === null ? (
        <p>The numbers of this run cannot be shown.</p>
      ) : (
        <>
          <table className="w-full max-w-prose">
            <thead className="text-left text-sm text-quiet">
              <tr>
                {["Target", "Result", "Needed", ""].map((name, index) => (
                  <th key={index} scope="col" className="py-1 pr-3 font-semibold">
                    {name || <span className="sr-only">Met or missed</span>}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y-2 divide-white">
              {metrics.targets.map((target) => {
                const { name, needed, isShare } = TARGETS[target.key];
                const value = target.value ?? "unknown";
                return (
                  <tr key={target.key}>
                    <th scope="row" className="py-2 pr-3 text-left font-semibold">
                      {name}
                    </th>
                    <td className="py-2 pr-3">{isShare ? percent(value) : value}</td>
                    <td className="py-2 pr-3">{needed}</td>
                    <td className={`py-2 font-bold ${target.is_met ? "text-human" : "text-alert"}`}>
                      {target.is_met ? "met" : "missed"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-3 text-sm">
            {metrics.scored} of {metrics.graded} graded and {metrics.adversarial} adversarial
            submissions. So few give only rough estimates.
          </p>
          <ul className="mt-2 list-disc pl-5 text-sm">
            {metrics.obstacles.map((obstacle) => (
              <li key={obstacle}>{obstacle}</li>
            ))}
          </ul>
        </>
      )}
      {run.approval === null ? (
        <Decide run={run} />
      ) : (
        <p className="mt-3 text-sm">
          Approved on {moment(run.approval.approved_at)}
          {run.approval.justification !== null && `: ${run.approval.justification}`}
        </p>
      )}
    </article>
  );
}

function Decide({ run }: { run: Run }) {
  const queries = useQueryClient();
  const [reason, setReason] = useState("");
  const isLongEnough = reason.trim().replace(/\s+/g, " ").length >= MIN_REASON;

  async function approve() {
    const answer = api.POST("/admin/benchmarks/{run_id}/approval", {
      params: { path: { run_id: run.id } },
      body: { justification: run.meets_all ? null : reason },
    });
    await unwrap(answer);
    await queries.invalidateQueries({ queryKey: ["benchmarks"] });
    await queries.invalidateQueries({ queryKey: ["settings"] });
  }

  if (run.meets_all) {
    return (
      <div className="mt-4">
        <Confirm
          action="Accept this benchmark"
          busy="Accepting…"
          title="Accept this benchmark?"
          onConfirm={approve}
        >
          <p>
            Afterwards scoring without a judge can be switched on. This is recorded and cannot be
            undone, but the switch can always be turned off.
          </p>
        </Confirm>
      </div>
    );
  }
  return (
    <details className="mt-4">
      <summary className="cursor-pointer font-semibold">Approve an exception</summary>
      <div className="mt-3 flex flex-col items-start gap-4">
        <p className="max-w-prose">
          The evaluators have not shown that they are good enough. With an exception, scoring
          without a judge becomes possible all the same.
        </p>
        <div className="w-full">
          <TextField
            label="Reason for the exception"
            hint={`At least ${MIN_REASON} characters. It is stored for good.`}
            rows={3}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </div>
        <Confirm
          action="Approve the exception"
          busy="Approving…"
          title="Approve an exception for this benchmark?"
          look="danger"
          disabled={!isLongEnough}
          onConfirm={approve}
        >
          <p>
            Wrong scores could reach teams without a person having seen them. This is recorded with
            your reason and cannot be undone.
          </p>
        </Confirm>
      </div>
    </details>
  );
}
