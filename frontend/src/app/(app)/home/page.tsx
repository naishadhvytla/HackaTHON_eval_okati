"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useAccount, type Role } from "@/auth/session";

/** The first page after signing in: the one with the most work for this person. */
const FIRST: readonly (readonly [Role, string])[] = [
  ["JUDGE", "/judge"],
  ["ORGANIZER", "/organize"],
  ["ADMINISTRATOR", "/admin/people"],
  ["STUDENT", "/hackathons"],
];

export default function HomePage() {
  const router = useRouter();
  const { data: account } = useAccount();
  useEffect(() => {
    const first = FIRST.find(([role]) => account?.roles.includes(role));
    if (first !== undefined) router.replace(first[1]);
  }, [account, router]);
  return null;
}
