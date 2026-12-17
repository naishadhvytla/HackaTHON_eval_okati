"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";
import { PageHead } from "@/components/page";

import { HackathonForm } from "../hackathon-form";

export function NewHackathon() {
  const router = useRouter();
  const queries = useQueryClient();
  const [isLeaving, leave] = useTransition();

  async function create(details: Schema["HackathonDetails"]) {
    const made = await unwrap(api.POST("/hackathons", { body: details }));
    await queries.invalidateQueries({ queryKey: ["hackathons"] });
    leave(() => router.replace(`/organize/${made.id}`));
  }

  return (
    <>
      <PageHead title="New hackathon">
        <p>It starts as a draft that only you can see. Publish it when everything is ready.</p>
      </PageHead>
      <HackathonForm action="Create the draft" isLeaving={isLeaving} onSave={create} />
    </>
  );
}
