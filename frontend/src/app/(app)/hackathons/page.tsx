import type { Metadata } from "next";

import { HackathonList } from "./hackathon-list";

export const metadata: Metadata = { title: "Hackathons" };

export default function HackathonsPage() {
  return <HackathonList />;
}
