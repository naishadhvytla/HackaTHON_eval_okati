"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { auth } from "@/auth/client";
import { signInMessage } from "@/auth/messages";
import { useUserId } from "@/auth/session";
import { Entry } from "@/components/entry";
import { Button, ButtonLink } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Notice } from "@/components/ui/notice";
import { useWork } from "@/lib/use-work";

/** The link in the email signs the person in. Then the password can be changed. */
export function NewPasswordForm() {
  const router = useRouter();
  const userId = useUserId();
  const [password, setPassword] = useState("");
  const { isWorking, error, run } = useWork();

  async function save(event: FormEvent) {
    event.preventDefault();
    const isDone = await run(async () => {
      const { error: refusal } = await auth().updateUser({ password });
      if (refusal) throw refusal;
    });
    if (isDone) router.replace("/home");
  }

  if (userId === null) {
    return (
      <Entry title="This link does not work any more">
        <p>It has been used already, it is too old, or it was opened in another browser.</p>
        <ButtonLink href="/forgot-password">Send me a new link</ButtonLink>
      </Entry>
    );
  }
  return (
    <Entry title="Choose a new password">
      <form onSubmit={save} className="flex flex-col gap-5">
        <Field
          label="New password"
          hint="At least 8 characters"
          type="password"
          autoComplete="new-password"
          minLength={8}
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        {error !== null && <Notice kind="alert" isNews>{signInMessage(error)}</Notice>}
        <Button type="submit" disabled={userId === undefined} busy={isWorking && "Saving…"}>
          Save the new password
        </Button>
      </form>
    </Entry>
  );
}
