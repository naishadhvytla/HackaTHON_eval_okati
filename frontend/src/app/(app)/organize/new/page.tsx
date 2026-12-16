import type { Metadata } from "next";

import { NewHackathon } from "./new-hackathon";

export const metadata: Metadata = { title: "New hackathon" };

export default function NewHackathonPage() {
  return <NewHackathon />;
}
