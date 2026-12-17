"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { api } from "@/api/client";
import { unwrap } from "@/api/problem";
import { auth } from "@/auth/client";
import { signInMessage } from "@/auth/messages";
import { Entry } from "@/components/entry";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Notice } from "@/components/ui/notice";
import { useWork } from "@/lib/use-work";

export function SignInForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { isWorking, error, run } = useWork();

  async function signIn(event: FormEvent) {
    event.preventDefault();
    const isDone = await run(async () => {
      const { error: refusal } = await auth().signInWithPassword({ email, password });
      if (refusal) throw refusal;
    });
    if (!isDone) return;
    // For the log. If it fails, for example without an account yet, the next page deals with it.
    await unwrap(api.POST("/account/sign-in")).catch(() => undefined);
    router.replace("/home");
  }

  return (
    <Entry title="Sign in">
      <form onSubmit={signIn} className="flex flex-col gap-5">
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
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        {error !== null && <Notice kind="alert" isNews>{signInMessage(error)}</Notice>}
        <Button type="submit" busy={isWorking && "Signing in…"}>
          Sign in
        </Button>
      </form>
      <p>
        <Link href="/forgot-password" className="underline">
          Forgot your password?
        </Link>
      </p>
      <p>
        No account yet?{" "}
        <Link href="/register" className="underline">
          Create one
        </Link>
      </p>
    </Entry>
  );
}
