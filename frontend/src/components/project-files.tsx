"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type ReactNode } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { projectQuery } from "@/api/queries";
import { API_URL } from "@/lib/config";
import { useWork } from "@/lib/use-work";

import { Button } from "./ui/button";
import { Confirm } from "./ui/confirm";
import { Problem } from "./ui/notice";

const MOST_FILES = 5;
const MEGABYTE = 1024 * 1024;

function size(bytes: number): string {
  return bytes < MEGABYTE
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / MEGABYTE).toFixed(1)} MB`;
}

interface ProjectFilesProps {
  project: Schema["SubmissionView"];
  /** While the project is a draft of the own team. */
  canChange?: boolean;
  /** Whether files are on their way. A project must not be submitted without them. */
  onUploading?: (isUploading: boolean) => void;
  children?: ReactNode;
}

export function ProjectFiles(props: ProjectFilesProps) {
  const { project, canChange = false, onUploading, children } = props;
  const queries = useQueryClient();
  const picker = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState<string | null>(null);
  const { error, run } = useWork();
  const refresh = () => queries.invalidateQueries({ queryKey: projectQuery(project.id).queryKey });

  async function upload(chosen: FileList | null) {
    onUploading?.(true);
    for (const file of Array.from(chosen ?? [])) {
      setUploading(file.name);
      const isDone = await run(async () => {
        const form = new FormData();
        form.append("file", file);
        await unwrap(
          api.POST("/submissions/{submission_id}/files", {
            params: { path: { submission_id: project.id } },
            body: { file: "" },
            bodySerializer: () => form,
          }),
        );
        await refresh();
      });
      if (!isDone) break;
    }
    setUploading(null);
    onUploading?.(false);
    if (picker.current !== null) picker.current.value = "";
  }

  async function open(fileId: string) {
    const { url } = await unwrap(
      api.GET("/submissions/{submission_id}/files/{file_id}/link", {
        params: { path: { submission_id: project.id, file_id: fileId } },
      }),
    );
    // The answer is always a download, so this page stays where it is.
    window.location.assign(new URL(url, API_URL));
  }

  async function remove(fileId: string) {
    await unwrap(
      api.DELETE("/submissions/{submission_id}/files/{file_id}", {
        params: { path: { submission_id: project.id, file_id: fileId } },
      }),
    );
    await refresh();
  }

  return (
    <section aria-labelledby="files" className="flex flex-col gap-3">
      <h2 id="files" className="text-lg font-bold">
        Files
      </h2>
      {children}
      {project.files.length === 0 && <p>No file was uploaded.</p>}
      <ul className="divide-y-2 divide-field">
        {project.files.map((file) => (
          <li key={file.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
            <span className="min-w-0 flex-1 break-all">
              {file.name ?? "Deleted after 180 days"}{" "}
              <span className="text-sm text-quiet">{size(file.size)}</span>
            </span>
            {file.name !== null && (
              <Button look="text" onClick={() => run(() => open(file.id))}>
                Download<span className="sr-only"> {file.name}</span>
              </Button>
            )}
            {canChange && (
              <Confirm
                action="Delete"
                busy="Deleting…"
                title={`Delete ${file.name ?? "this file"}?`}
                look="plain"
                onConfirm={() => remove(file.id)}
              >
                <p>You can upload it again until the deadline.</p>
              </Confirm>
            )}
          </li>
        ))}
      </ul>
      {canChange && (
        <div>
          <input
            ref={picker}
            id="file-picker"
            type="file"
            multiple
            accept=".pdf,.docx,.pptx,.md,.markdown"
            className="peer sr-only"
            disabled={uploading !== null || project.files.length >= MOST_FILES}
            onChange={(event) => void upload(event.target.files)}
          />
          <label
            htmlFor="file-picker"
            className="inline-flex min-h-11 cursor-pointer items-center rounded-md border-2 border-line bg-white px-5 py-2 font-semibold peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-reading-a peer-disabled:cursor-not-allowed peer-disabled:opacity-55 hover:bg-field"
          >
            {uploading === null ? "Upload files" : `Uploading ${uploading}…`}
          </label>
        </div>
      )}
      <Problem error={error} />
    </section>
  );
}
