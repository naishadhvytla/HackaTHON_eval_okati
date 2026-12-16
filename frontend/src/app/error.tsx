"use client";

import { Button } from "@/components/ui/button";

/** A fault in our own page. Its text is for programmers, so it is not shown. */
export default function PageError({ reset }: { error: Error; reset: () => void }) {
  return (
    <main className="mx-auto flex max-w-3xl flex-col items-start gap-4 p-8">
      <h1 className="text-xl font-bold">This page stopped working</h1>
      <p>Nothing you have saved is lost. Try again, or reload the page.</p>
      <Button onClick={reset}>Try again</Button>
    </main>
  );
}
