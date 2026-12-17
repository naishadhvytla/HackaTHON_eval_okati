"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { useAccount } from "@/auth/session";
import { ProfileForm } from "@/components/profile-form";
import { Notice } from "@/components/ui/notice";
import { ROLE_NAMES } from "@/lib/words";

export function AccountPage() {
  const queries = useQueryClient();
  const { data: account } = useAccount();
  const [isSaved, setIsSaved] = useState(false);
  if (account === undefined) return null;

  async function save(profile: Schema["ProfileUpdate"]) {
    setIsSaved(false);
    await unwrap(api.PUT("/account", { body: profile }));
    await queries.invalidateQueries({ queryKey: ["account"] });
    setIsSaved(true);
  }

  return (
    <div className="flex max-w-xl flex-col gap-6">
      <h1 className="text-xl font-bold">Your account</h1>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
        <dt className="text-quiet">Email address</dt>
        <dd className="break-all">{account.email}</dd>
        <dt className="text-quiet">Roles</dt>
        <dd>{account.roles.map((role) => ROLE_NAMES[role]).join(", ")}</dd>
      </dl>
      <ProfileForm
        name={account.display_name}
        college={account.college ?? ""}
        action="Save changes"
        onSave={save}
      />
      {isSaved && <Notice kind="good" isNews>Your changes are saved.</Notice>}
    </div>
  );
}
