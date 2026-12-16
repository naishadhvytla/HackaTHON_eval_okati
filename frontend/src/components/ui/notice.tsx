import type { ReactNode } from "react";

import { problemFrom } from "@/api/problem";

const LOOK = {
  plain: "bg-field",
  good: "bg-human-field",
  alert: "bg-alert-field",
} as const;

interface NoticeProps {
  kind?: keyof typeof LOOK;
  title?: string;
  children: ReactNode;
}

/** An alert is read out at once by a screen reader, the others when there is a pause. */
export function Notice({ kind = "plain", title, children }: NoticeProps) {
  return (
    <div role={kind === "alert" ? "alert" : "status"} className={`rounded-md p-4 ${LOOK[kind]}`}>
      {title !== undefined && <p className="font-bold">{title}</p>}
      {children}
    </div>
  );
}

/** What went wrong. The number helps whoever looks into the server's log. */
export function Problem({ error, title }: { error: unknown; title?: string }) {
  if (error === null || error === undefined) return null;
  const problem = problemFrom(error);
  return (
    <Notice kind="alert" {...(title === undefined ? {} : { title })}>
      <p>{problem.message}</p>
      {problem.code === "INTERNAL" && problem.requestId !== null && (
        <p className="text-sm">Number of this error: {problem.requestId}</p>
      )}
    </Notice>
  );
}
