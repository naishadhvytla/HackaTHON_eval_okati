import type { ReactNode } from "react";

interface PageHeadProps {
  title: string;
  /** The state, in words. */
  state?: string;
  children?: ReactNode;
}

export function PageHead({ title, state, children }: PageHeadProps) {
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

/** Text that somebody typed in. React shows it as it is, never as HTML (SEC-06). */
export function Written({ children }: { children: string }) {
  return <p className="max-w-prose break-words whitespace-pre-wrap">{children}</p>;
}
