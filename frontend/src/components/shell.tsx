"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { auth } from "@/auth/client";
import { useAccount, type Role } from "@/auth/session";
import { IS_DEMO } from "@/lib/config";

import { Connection } from "./connection";
import { Mark } from "./mark";

interface Section {
  href: string;
  label: string;
  role: Role;
}

const SECTIONS: readonly Section[] = [
  { href: "/hackathons", label: "Hackathons", role: "STUDENT" },
  { href: "/organize", label: "Organize", role: "ORGANIZER" },
  { href: "/judge", label: "Judge", role: "JUDGE" },
  { href: "/admin/people", label: "People", role: "ADMINISTRATOR" },
  { href: "/admin/reports", label: "Reports", role: "ADMINISTRATOR" },
  { href: "/admin/settings", label: "Settings", role: "ADMINISTRATOR" },
  { href: "/admin/log", label: "Audit log", role: "ADMINISTRATOR" },
];

const LINK = "rounded-md px-3 py-2 font-semibold hover:bg-field-strong aria-[current]:bg-ink aria-[current]:text-white";

export function Shell({ children }: { children: ReactNode }) {
  const { data: account } = useAccount();
  const pathname = usePathname();

  // The guard of the page sends everybody away who is not signed in any more.
  const signOut = () => auth().signOut();

  const isHere = (href: string) => pathname === href || pathname.startsWith(`${href}/`);
  return (
    <>
      <a
        href="#content"
        className="sr-only z-10 rounded-md bg-ink p-3 text-white focus:not-sr-only focus:absolute focus:m-2"
      >
        Skip to the content
      </a>
      <header className="bg-field">
        {IS_DEMO && (
          <p className="bg-ink px-4 py-2 text-center text-sm text-white">
            Demo with made-up data. The evaluators follow a script; no AI reads anything here.
          </p>
        )}
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 sm:px-8">
          <Link href="/" className="flex items-center gap-2 text-lg font-bold no-underline">
            <Mark />
            Dual Lens
          </Link>
          {account !== undefined && (
            <>
              <nav aria-label="Sections" className="order-last flex w-full flex-wrap gap-1 max-md:-mx-3 md:order-none md:w-auto md:flex-1">
                {SECTIONS.filter((section) => account.roles.includes(section.role)).map(
                  ({ href, label }) => (
                    <Link
                      key={href}
                      href={href}
                      aria-current={isHere(href) ? "page" : undefined}
                      className={LINK}
                    >
                      {label}
                    </Link>
                  ),
                )}
              </nav>
              <div className="ml-auto flex min-w-0 flex-wrap items-center gap-1">
                <Link
                  href="/account"
                  aria-current={isHere("/account") ? "page" : undefined}
                  className={LINK}
                >
                  {account.display_name}
                </Link>
                <button type="button" onClick={signOut} className={LINK}>
                  Sign out
                </button>
              </div>
            </>
          )}
        </div>
      </header>
      <main id="content" tabIndex={-1} className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 focus:outline-none sm:px-8">
        <Connection />
        {children}
      </main>
    </>
  );
}
