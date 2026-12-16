import type { Schema } from "@/api/client";

import { OutsideLink } from "./outside-link";
import { Written } from "./page";

const TEXTS = [
  ["abstract", "Abstract"],
  ["alignment", "How it answers the task"],
  ["technologies", "Technologies"],
] as const;

/** What a team wrote about its project, for reading. */
export function ProjectDetails({ project }: { project: Schema["SubmissionView"] }) {
  return (
    <div className="flex flex-col gap-6">
      {TEXTS.map(([name, label]) => {
        const text = project[name];
        return (
          text !== null && (
            <section key={name}>
              <h2 className="font-bold">{label}</h2>
              <Written>{text}</Written>
            </section>
          )
        );
      })}
      {(project.github_url ?? project.demo_url) !== null && (
        <section className="flex flex-col gap-1">
          <h2 className="font-bold">Links</h2>
          {project.github_url !== null && <OutsideLink href={project.github_url} />}
          {project.demo_url !== null && <OutsideLink href={project.demo_url} />}
        </section>
      )}
    </div>
  );
}
