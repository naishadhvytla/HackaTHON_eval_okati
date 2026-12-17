import type { Metadata } from "next";

import { HackathonReport } from "@/components/hackathon-report";

export const metadata: Metadata = { title: "Report" };

export default async function Page({ params }: PageProps<"/organize/[id]/report">) {
  return <HackathonReport id={(await params).id} />;
}
