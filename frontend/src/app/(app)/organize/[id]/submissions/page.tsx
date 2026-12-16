import type { Metadata } from "next";

import { Submissions } from "./submissions";

export const metadata: Metadata = { title: "Submissions" };

export default async function Page({ params }: PageProps<"/organize/[id]/submissions">) {
  return <Submissions hackathonId={(await params).id} />;
}
