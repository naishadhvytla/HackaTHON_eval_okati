"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { hackathonQuery, projectQuery } from "@/api/queries";
import { NotLoaded, PageHead } from "@/components/page";
import { ProjectDetails } from "@/components/project-details";
import { ProjectFiles } from "@/components/project-files";
import { Notice } from "@/components/ui/notice";
import { moment } from "@/lib/dates";
import { SUBMISSION_STATES } from "@/lib/words";

import { ProjectForm } from "./project-form";
import { Result } from "./result";

export function ProjectPage({ id }: { id: string }) {
  const project = useQuery(projectQuery(id));
  // The moment it was opened: text must not vanish because the deadline passes while one writes.
  const [openedAt] = useState(() => new Date());
  const hackathonId = project.data?.hackathon_id;
  const hackathon = useQuery({
    ...hackathonQuery(hackathonId ?? ""),
    enabled: hackathonId !== undefined,
  });
  if (project.data === undefined) return <NotLoaded query={project} />;

  const { state, title, submitted_at: submittedAt } = project.data;
  // Without the hackathon nobody can say whether a draft may still be changed.
  if (state === "DRAFT" && hackathon.data === undefined) return <NotLoaded query={hackathon} />;
  const deadline = hackathon.data?.submission_deadline ?? null;
  const isOpen =
    hackathon.data?.state === "PUBLISHED" && deadline !== null && new Date(deadline) > openedAt;
  const isEditable = state === "DRAFT" && isOpen;
  return (
    <>
      <PageHead title={title ?? "Your project"} state={SUBMISSION_STATES[state]}>
        {hackathon.data && (
          <p>
            For{" "}
            <Link href={`/hackathons/${hackathon.data.id}`} className="underline">
              {hackathon.data.title}
            </Link>
            {isEditable && deadline !== null && (
              <>
                . Submit by <strong>{moment(deadline)}</strong>.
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
