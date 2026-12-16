"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { hackathonQuery, projectQuery } from "@/api/queries";
import { Loading, PageHead } from "@/components/page";
import { ProjectDetails } from "@/components/project-details";
import { ProjectFiles } from "@/components/project-files";
import { Notice, Problem } from "@/components/ui/notice";
import { moment } from "@/lib/dates";
import { SUBMISSION_STATES } from "@/lib/words";

import { ProjectForm } from "./project-form";
import { Result } from "./result";

export function ProjectPage({ id }: { id: string }) {
  const project = useQuery(projectQuery(id));
  const hackathonId = project.data?.hackathon_id;
  const hackathon = useQuery({
    ...hackathonQuery(hackathonId ?? ""),
    enabled: hackathonId !== undefined,
  });
  if (project.isPending) return <Loading />;
  if (project.error !== null) return <Problem error={project.error} />;

  const { state, title, submitted_at: submittedAt } = project.data;
  const isEditable = state === "DRAFT" && hackathon.data?.state === "PUBLISHED";
  return (
    <>
      <PageHead title={title ?? "Your project"} state={SUBMISSION_STATES[state]}>
        {hackathon.data && (
          <p>
            For{" "}
            <Link href={`/hackathons/${hackathon.data.id}`} className="underline">
              {hackathon.data.title}
            </Link>
            {isEditable && hackathon.data.submission_deadline !== null && (
              <>
                . Submit by <strong>{moment(hackathon.data.submission_deadline)}</strong>.
              </>
            )}
          </p>
        )}
      </PageHead>
      {state === "RELEASED" && <Result projectId={id} />}
      {isEditable ? (
        <ProjectForm project={project.data} />
      ) : (
        <div className="flex flex-col gap-8">
          {submittedAt !== null && state !== "RELEASED" && (
            <Notice kind="good" title={`Submitted on ${moment(submittedAt)}`}>
              <p>Your project can no longer be changed. You get an email when the results are out.</p>
            </Notice>
          )}
          {state === "DRAFT" && hackathon.data && (
            <Notice>This project was never submitted, and the hackathon is not open any more.</Notice>
          )}
          <ProjectDetails project={project.data} />
          <ProjectFiles project={project.data} />
        </div>
      )}
    </>
  );
}
