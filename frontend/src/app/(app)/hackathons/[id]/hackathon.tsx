"use client";

import { useQuery } from "@tanstack/react-query";

import { hackathonQuery, rubricsQuery } from "@/api/queries";
import { NotLoaded, PageHead, Written } from "@/components/page";
import { Notice } from "@/components/ui/notice";
import { moment, timeLeft } from "@/lib/dates";
import { useNow } from "@/lib/use-now";
import { HACKATHON_STATES } from "@/lib/words";

import { YourTeam } from "./your-team";

export function HackathonPage({ id }: { id: string }) {
  const now = useNow();
  const query = useQuery(hackathonQuery(id));
  const hackathon = query.data;
  if (hackathon === undefined) return <NotLoaded query={query} />;

  const deadline = hackathon.submission_deadline;
  const left = deadline === null ? null : timeLeft(deadline, now);
  const isOpen = hackathon.state === "PUBLISHED" && left !== null;
  return (
    <>
      <PageHead title={hackathon.title} state={HACKATHON_STATES[hackathon.state]}>
        {deadline !== null && (
          <p>
            Submit by <strong>{moment(deadline)}</strong>
            {isOpen ? `, ${left} left.` : ". This time is over."}
          </p>
        )}
      </PageHead>
      <div className="grid gap-12 lg:grid-cols-[1fr_24rem]">
        <div className="flex flex-col gap-8">
          {hackathon.description !== "" && <Written>{hackathon.description}</Written>}
          <section aria-labelledby="task">
            <h2 id="task" className="mb-2 text-lg font-bold">
              The task
            </h2>
            <Written>{hackathon.problem_statement}</Written>
          </section>
          <Criteria hackathonId={id} />
        </div>
        {hackathon.is_own ? (
          <Notice>You organize this hackathon, so you cannot take part in it.</Notice>
        ) : (
          <YourTeam hackathon={hackathon} isOpen={isOpen} />
        )}
      </div>
    </>
  );
}

function Criteria({ hackathonId }: { hackathonId: string }) {
  const { data } = useQuery(rubricsQuery(hackathonId));
  const approved = data?.rubrics.find((rubric) => rubric.state === "APPROVED");
  return (
    <section aria-labelledby="criteria">
      <h2 id="criteria" className="mb-2 text-lg font-bold">
        How projects are scored
      </h2>
      {approved === undefined ? (
        <p className="text-quiet">The organizer has not published the criteria yet.</p>
      ) : (
        <table className="w-full max-w-prose">
          <thead className="text-left text-sm text-quiet">
            <tr>
              <th className="py-1 font-semibold">Criterion</th>
              <th className="py-1 text-right font-semibold">Marks</th>
            </tr>
          </thead>
          <tbody className="divide-y-2 divide-field">
            {approved.criteria.map((criterion) => (
              <tr key={criterion.criterion_id} className="align-top">
                <td className="py-2 pr-4">
                  <span className="font-semibold">{criterion.name}</span>
                  {criterion.description !== "" && (
                    <span className="block text-sm whitespace-pre-wrap">{criterion.description}</span>
                  )}
                </td>
                <td className="py-2 text-right">{criterion.max_marks}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
