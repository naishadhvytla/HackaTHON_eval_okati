"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { api, type Schema } from "@/api/client";
import { problemFrom, unwrap } from "@/api/problem";
import { useAccount, useUserId } from "@/auth/session";
import { Entry } from "@/components/entry";
import { ProfileForm } from "@/components/profile-form";
import { ButtonLink } from "@/components/ui/button";
import { Problem } from "@/components/ui/notice";

/** Where the link in the first email leads. The address is confirmed, the name still missing. */
export function Welcome() {
  const router = useRouter();
  const queries = useQueryClient();
  const userId = useUserId();
  const { data: account, isPending, error } = useAccount();

  useEffect(() => {
    if (account !== undefined) router.replace("/home");
  }, [account, router]);

  async function register(profile: Schema["ProfileUpdate"]) {
    await unwrap(api.POST("/account", { body: profile }));
    await queries.invalidateQueries({ queryKey: ["account"] });
  }

  if (userId === undefined || account !== undefined || (userId !== null && isPending)) return null;
  if (userId === null) {
    return (
      <Entry title="Sign in to go on">
        <p>
          The link has been used already, or it was opened in another browser. Your address may be
          confirmed all the same.
        </p>
        <ButtonLink href="/sign-in">Sign in</ButtonLink>
      </Entry>
    );
  }
  if (problemFrom(error).code !== "NOT_REGISTERED") {
    return <Problem error={error} title="Your account did not load" />;
  }
  return (
    <Entry title="Who are you?">
      <p>Your email address is confirmed. One step is left.</p>
      <ProfileForm action="Finish my registration" onSave={register} />
    </Entry>
  );
}
