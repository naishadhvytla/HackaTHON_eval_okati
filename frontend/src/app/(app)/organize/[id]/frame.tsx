"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { hackathonQuery } from "@/api/queries";
import { Loading, PageHead } from "@/components/page";
import { Problem } from "@/components/ui/notice";
import { HACKATHON_STATES } from "@/lib/words";

const PARTS = [
  ["", "Overview"],
  ["/rubric", "Rubric"],
  ["/submissions", "Submissions"],
] as const;

export function HackathonFrame({ id, children }: { id: string; children: ReactNode }) {
  const pathname = usePathname();
  const { data, error, isPending } = useQuery(hackathonQuery(id));
  if (isPending) return <Loading />;
  if (error !== null) return <Problem error={error} />;
  if (!data.is_own) return <p>Somebody else organizes this hackathon.</p>;
  return (
    <>
      <PageHead title={data.title} state={HACKATHON_STATES[data.state]}>
        <nav aria-label="Parts of this hackathon" className="flex flex-wrap gap-1">
          {PARTS.map(([part, label]) => {
            const href = `/organize/${id}${part}`;
            return (
              <Link
                key={part}
                href={href}
                aria-current={pathname === href ? "page" : undefined}
                className="border-b-4 border-transparent px-3 py-2 font-semibold hover:border-line aria-[current]:border-ink"
              >
                {label}
              </Link>
            );
          })}
        </nav>
      </PageHead>
      {children}
    </>
  );
}
