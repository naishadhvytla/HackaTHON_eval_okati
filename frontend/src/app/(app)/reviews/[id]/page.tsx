import type { Metadata } from "next";

import { ReviewPage } from "./review";

export const metadata: Metadata = { title: "Comparison" };

export default async function Page({ params }: PageProps<"/reviews/[id]">) {
  return <ReviewPage jobId={(await params).id} />;
}
