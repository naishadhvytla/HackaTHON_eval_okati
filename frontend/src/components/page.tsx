"use client";

import { useEffect, type ReactNode } from "react";

import { Problem } from "./ui/notice";

interface PageHeadProps {
  title: string;
  /** Which part of it this page is, for the title of the browser's tab. */
  part?: string | undefined;
  /** The state, in words. */
  state?: string;
  children?: ReactNode;
}

export function PageHead({ title, part, state, children }: PageHeadProps) {
  useTitle(part === undefined ? title : `${part}, ${title}`);
  return (
    <div className="mb-8 flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="text-xl font-bold sm:text-2xl">{title}</h1>
        {state !== undefined && <State>{state}</State>}
      </div>
      {children}
    </div>
  );
}

export function State({ children }: { children: ReactNode }) {
  return (
    <span className="inline-block rounded-sm bg-field-strong px-2 py-0.5 text-sm font-semibold whitespace-nowrap">
      {children}
    </span>
  );
}

export function Loading() {
  return (
    <p role="status" className="py-8 text-quiet">
      Loading…
    </p>
  );
}

interface NotLoadedProps {
  query: { error: unknown };
  title?: string;
}

/**
 * In place of data that is not there yet, or could not be loaded.
 *
 * Only while there is none: a page that has its data stays open when a refresh fails, so that
 * nothing is lost that somebody is typing.
 */
export function NotLoaded({ query, title }: NotLoadedProps) {
  if (query.error === null) return <Loading />;
  return <Problem error={query.error} {...(title === undefined ? {} : { title })} />;
}

/** The title of the tab. Screen readers also say it when a page opens. */
export function useTitle(title: string): void {
  useEffect(() => {
    document.title = `${title} | Dual Lens`;
  }, [title]);
}

/** Text that somebody typed in. React shows it as it is, never as HTML (SEC-06). */
export function Written({ children }: { children: string }) {
  return <p className="max-w-prose break-words whitespace-pre-wrap">{children}</p>;
}
