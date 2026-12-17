"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { problemFrom } from "@/api/problem";
import { announce } from "@/lib/announce";

const LOOK = {
  plain: "bg-field",
  good: "bg-human-field",
  alert: "bg-alert-field",
} as const;

interface NoticeProps {
  kind?: keyof typeof LOOK;
  title?: string;
  /** It tells what has just happened, so screen readers say it too. */
  isNews?: boolean;
  children?: ReactNode;
}

export function Notice({ kind = "plain", title, isNews = false, children }: NoticeProps) {
  const box = useRef<HTMLDivElement>(null);
  const isAlert = isNews && kind === "alert";
  useEffect(() => {
    if (isNews && !isAlert) announce(title ?? box.current?.textContent ?? "");
  }, [isNews, isAlert, title]);
  return (
    <div
      ref={box}
      role={isAlert ? "alert" : undefined}
      className={`rounded-md p-4 ${LOOK[kind]}`}
    >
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
    <Notice kind="alert" isNews {...(title === undefined ? {} : { title })}>
      <p>{problem.message}</p>
      {problem.code === "INTERNAL" && problem.requestId !== null && (
        <p className="text-sm">Number of this error: {problem.requestId}</p>
      )}
    </Notice>
  );
}
