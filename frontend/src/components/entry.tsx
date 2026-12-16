import type { ReactNode } from "react";

/** The frame of the pages with one short form. */
export function Entry({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex w-full max-w-md flex-col gap-6 py-6">
      <h1 className="text-xl font-bold">{title}</h1>
      {children}
    </div>
  );
}
