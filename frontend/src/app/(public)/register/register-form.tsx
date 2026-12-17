"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { auth } from "@/auth/client";
import { signInMessage } from "@/auth/messages";
import { Entry } from "@/components/entry";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Notice } from "@/components/ui/notice";
import { useWork } from "@/lib/use-work";

const MIN_PASSWORD = 8;

export function RegisterForm() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [isSent, setIsSent] = useState(false);
  const { isWorking, error, run } = useWork();

  async function register(event: FormEvent) {
    event.preventDefault();
    const isDone = await run(async () => {
      const { error: refusal } = await auth().signUp({
        email,
        password,
        options: { emailRedirectTo: `${window.location.origin}/welcome` },
      });
      // Whether an address has an account is nobody's business: the answer is always the same.
      if (refusal && refusal.code !== "user_already_exists") throw refusal;
    });
    setIsSent(isDone);
  }

  if (isSent) {
    return (
      <Entry title="Check your email">
        <p>
          We have sent a link to <strong>{email}</strong>. Open it in this browser to finish your
          registration.
        </p>
        <p>
          Nothing after a few minutes? Look into your spam folder. If you already have an account,{" "}
          <Link href="/sign-in" className="underline">
            sign in
          </Link>{" "}
          instead.
        </p>
      </Entry>
    );
  }
  return (
    <Entry title="Create an account">
      <p>
        Every new account is a student account. Organizers and judges get their role from an
        administrator afterwards.
      </p>
      <form onSubmit={register} className="flex flex-col gap-5">
        <Field
          label="Email address"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <Field
          label="Password"
          hint={`At least ${MIN_PASSWORD} characters`}
          type="password"
          autoComplete="new-password"
          minLength={MIN_PASSWORD}
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        {error !== null && <Notice kind="alert" isNews>{signInMessage(error)}</Notice>}
        <Button type="submit" busy={isWorking && "Creating your account…"}>
          Create an account
        </Button>
      </form>
    </Entry>
  );
}
