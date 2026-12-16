import type { Metadata } from "next";

import { RubricPage } from "./rubric";

export const metadata: Metadata = { title: "Rubric" };

export default async function Page({ params }: PageProps<"/organize/[id]/rubric">) {
  return <RubricPage hackathonId={(await params).id} />;
}
