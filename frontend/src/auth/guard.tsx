"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { problemFrom } from "@/api/problem";
import { Problem } from "@/components/ui/notice";

import { useAccount, useUserId, type Role } from "./session";

function Waiting() {
  return (
    <p role="status" className="p-8 text-quiet">
      Loading…
    </p>
  );
}

/**
 * Shows its content to people who are signed in and registered, and have one of the roles.
 *
 * This only spares people pages that would stay empty: the server decides about every request.
 */
export function Guard({ roles, children }: { roles?: readonly Role[]; children: ReactNode }) {
  const router = useRouter();
  const userId = useUserId();
  const account = useAccount();
  const isMissing = account.isError && problemFrom(account.error).code === "NOT_REGISTERED";

  useEffect(() => {
    if (userId === null) router.replace("/sign-in");
    else if (isMissing) router.replace("/welcome");
  }, [userId, isMissing, router]);

  if (typeof userId !== "string" || isMissing) return <Waiting />;
  if (account.data === undefined) {
    if (account.error === null) return <Waiting />;
    return <Problem error={account.error} title="Your account did not load" />;
  }
  if (roles !== undefined && !roles.some((role) => account.data.roles.includes(role))) {
    return (
      <div className="py-8">
        <h1 className="text-xl font-bold">This page is not for your account</h1>
        <p>An administrator can give you the role it needs.</p>
      </div>
    );
  }
  return children;
}
