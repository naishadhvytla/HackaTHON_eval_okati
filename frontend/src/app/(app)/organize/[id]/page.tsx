import type { Metadata } from "next";

import { Overview } from "./overview";

export const metadata: Metadata = { title: "Overview" };

export default async function Page({ params }: PageProps<"/organize/[id]">) {
  return <Overview id={(await params).id} />;
}
