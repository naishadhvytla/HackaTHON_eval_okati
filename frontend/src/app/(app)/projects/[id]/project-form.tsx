"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, type Schema } from "@/api/client";
import { problemFrom, unwrap } from "@/api/problem";
import { projectQuery } from "@/api/queries";
import { ProjectFiles } from "@/components/project-files";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/ui/confirm";
import { Field, TextField } from "@/components/ui/field";
import { Notice, Problem } from "@/components/ui/notice";
import { announce } from "@/lib/announce";
import { useWork } from "@/lib/use-work";

type Project = Schema["SubmissionView"];
type Name = "title" | "abstract" | "alignment" | "technologies" | "github_url" | "demo_url";
type Draft = Record<Name, string>;

function draftOf(project: Project): Draft {
  return {
    title: project.title ?? "",
    abstract: project.abstract ?? "",
    alignment: project.alignment ?? "",
    technologies: project.technologies ?? "",
    github_url: project.github_url ?? "",
    demo_url: project.demo_url ?? "",
  };
}

export function ProjectForm({ project }: { project: Project }) {
  const queries = useQueryClient();
  const [draft, setDraft] = useState(() => draftOf(project));
  // What the server has of these texts, and since when. A newer version must not be overwritten.
  const [stored, setStored] = useState({ draft, version: project.updated_at });
  const [hasSaved, setHasSaved] = useState(false);
  const [hasAgreed, setHasAgreed] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const { isWorking, error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);
  const path = { submission_id: project.id };
  const isSaved = draft === stored.draft;
  const isOlder = new Date(project.updated_at) > new Date(stored.version) && !isWorking;

  function showNewVersion() {
    const theirs = draftOf(project);
    setDraft(theirs);
    setStored({ draft: theirs, version: project.updated_at });
    setHasSaved(false);
  }
  // Nothing was typed, so nothing can be lost: the form follows what the teammates do.
  if (isOlder && isSaved) showNewVersion();

  async function store() {
    const answer = await unwrap(
      api.PUT("/submissions/{submission_id}", {
        params: { path },
        body: { ...draft, based_on: stored.version },
      }),
    );
    setStored({ draft, version: answer.updated_at });
    queries.setQueryData(projectQuery(project.id).queryKey, answer);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setHasSaved(await run(store));
  }

  /** What is on the screen is submitted, not what was saved last. */
  async function submit() {
    const isDone = await run(async () => {
      await store();
      const submitted = await unwrap(
        api.POST("/submissions/{submission_id}/submit", {
          params: { path },
          body: { consent: true },
        }),
      );
      announce("Your project is submitted.");
      queries.setQueryData(projectQuery(project.id).queryKey, submitted);
      await queries.invalidateQueries({ queryKey: ["hackathon", project.hackathon_id] });
    });
    // The reason is shown next to the fields, so the question closes in both cases.
    return isDone;
  }

  const field = (name: Name) => ({
    value: draft[name],
    error: problem?.messageFor(name),
    onChange: (event: { target: { value: string } }) => {
      setDraft({ ...draft, [name]: event.target.value });
    },
  });

  return (
    <form onSubmit={save} noValidate className="flex max-w-3xl flex-col gap-8">
      <section aria-label="Description" className="flex flex-col gap-6">
        <Field label="Title" maxLength={200} {...field("title")} />
        <TextField
          label="Abstract"
          hint="What does it do, and for whom? A few sentences are enough."
          maxLength={10_000}
          {...field("abstract")}
        />
        <TextField label="How it answers the task" maxLength={10_000} {...field("alignment")} />
        <TextField label="Technologies" rows={2} maxLength={2_000} {...field("technologies")} />
        <Field
          label="GitHub repository (optional)"
          hint="It must be public. We read its README and the names of its files."
          type="url"
          placeholder="https://github.com/owner/name"
          {...field("github_url")}
        />
        <Field
          label="Demo (optional)"
          hint="Only judges open it. The AI evaluators cannot."
          type="url"
          placeholder="https://"
          {...field("demo_url")}
        />
      </section>
      <ProjectFiles project={project} canChange onUploading={setIsUploading}>
        <p className="text-sm text-quiet">
          Up to 5 files with at most 10 MB each: PDF, Word (.docx), PowerPoint (.pptx) or Markdown
          (.md). Text inside pictures cannot be read.
        </p>
      </ProjectFiles>
      <section aria-labelledby="use" className="flex flex-col gap-3 rounded-lg bg-field p-5">
        <h2 id="use" className="text-lg font-bold">
          How your work is used
        </h2>
        <ul className="list-disc space-y-1 pl-5">
          <li>Two AI services of different companies read it and score it.</li>
          <li>
            Before that, we remove your names, your college, email addresses and phone numbers. A
            name that we do not know can stay in the text.
          </li>
          <li>If the two differ, or anything looks wrong, a judge reads it and decides.</li>
          <li>Your texts and files are deleted 180 days after the results. Your score stays.</li>
        </ul>
        <label className="flex items-start gap-3 font-semibold">
          <input
            type="checkbox"
            checked={hasAgreed}
            onChange={(event) => setHasAgreed(event.target.checked)}
            className="mt-1 size-5 shrink-0 accent-ink"
          />
          Everyone in our team agrees to this.
        </label>
      </section>
      {problem !== null && <Problem error={problem} />}
      {isSaved && hasSaved && (
        <Notice kind="good" isNews>
          Your draft is saved.
        </Notice>
      )}
      {isOlder && !isSaved && (
        <Notice kind="alert" isNews title="Somebody in your team has saved another version">
          <p className="mb-3">
            If you keep your text, saving replaces theirs. To compare the two, open this page in
            another window first.
          </p>
          <div className="flex flex-wrap gap-3">
            <Button look="plain" onClick={() => setStored({ ...stored, version: project.updated_at })}>
              Keep my text
            </Button>
            <Button look="plain" onClick={showNewVersion}>
              Show the new version
            </Button>
          </div>
        </Notice>
      )}
      <div className="flex flex-wrap items-start gap-3">
        <Confirm
          action="Submit the project"
          busy="Submitting…"
          title="Submit the project?"
          disabled={!hasAgreed || isWorking || isUploading}
          onConfirm={submit}
        >
          <p>Afterwards nobody can change it any more, also not before the deadline.</p>
        </Confirm>
        <Button type="submit" look="plain" busy={isWorking && "Saving…"}>
          Save the draft
        </Button>
        {!hasAgreed && (
          <p className="self-center text-sm text-quiet">
            To submit, tick the box above that your team agrees.
          </p>
        )}
      </div>
    </form>
  );
}
