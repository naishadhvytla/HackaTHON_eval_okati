"use client";

import { useState, type FormEvent } from "react";

import { problemFrom } from "@/api/problem";
import type { Schema } from "@/api/client";
import { useWork } from "@/lib/use-work";

import { Button } from "./ui/button";
import { Field } from "./ui/field";
import { Problem } from "./ui/notice";

interface ProfileFormProps {
  name?: string;
  college?: string;
  action: string;
  onSave: (profile: Schema["ProfileUpdate"]) => Promise<unknown>;
}

export function ProfileForm({ name = "", college = "", action, onSave }: ProfileFormProps) {
  const [profile, setProfile] = useState({ display_name: name, college });
  const { isWorking, error, run } = useWork();
  const problem = error === null ? null : problemFrom(error);

  function save(event: FormEvent) {
    event.preventDefault();
    void run(() => onSave(profile));
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-5">
      <Field
        label="Your full name"
        hint="As it appears in your project. We remove it before an AI reads your work."
        autoComplete="name"
        maxLength={100}
        required
        value={profile.display_name}
        onChange={(event) => setProfile({ ...profile, display_name: event.target.value })}
        error={problem?.messageFor("display_name")}
      />
      <Field
        label="Your college (optional)"
        hint="It is removed from your work as well."
        autoComplete="organization"
        maxLength={150}
        value={profile.college}
        onChange={(event) => setProfile({ ...profile, college: event.target.value })}
        error={problem?.messageFor("college")}
      />
      {problem !== null && problem.fields.length === 0 && <Problem error={problem} />}
      <Button type="submit" busy={isWorking && "Saving…"}>
        {action}
      </Button>
    </form>
  );
}
