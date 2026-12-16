import type { Metadata } from "next";

import { HackathonPage } from "./hackathon";

export const metadata: Metadata = { title: "Hackathon" };

export default async function Page({ params }: PageProps<"/hackathons/[id]">) {
  return <HackathonPage id={(await params).id} />;
}
