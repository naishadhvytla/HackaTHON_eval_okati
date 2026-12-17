"use client";

import { useState, type FormEvent } from "react";

import { auth } from "@/auth/client";
import { signInMessage } from "@/auth/messages";
import { Entry } from "@/components/entry";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Notice } from "@/components/ui/notice";
import { useWork } from "@/lib/use-work";

export function ForgotPasswordForm() {
  const [email, setEmail] = useState("");
  const [isSent, setIsSent] = useState(false);
  const { isWorking, error, run } = useWork();

  async function send(event: FormEvent) {
    event.preventDefault();
    const isDone = await run(async () => {
      const { error: refusal } = await auth().resetPasswordForEmail(email, {
        redirectTo: `${window.location.origin}/new-password`,
      });
      if (refusal) throw refusal;
    });
    setIsSent(isDone);
  }

  return (
    <Entry title="Forgotten password">
      <form onSubmit={send} className="flex flex-col gap-5">
        <Field
          label="Email address of your account"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        {error !== null && <Notice kind="alert" isNews>{signInMessage(error)}</Notice>}
        {isSent && (
          <Notice kind="good" isNews>
            If there is an account with this address, a link is on its way. Open it in this browser.
          </Notice>
        )}
        <Button type="submit" busy={isWorking && "Sending…"}>
          Send me a link
        </Button>
      </form>
    </Entry>
  );
}
