import type { Metadata } from "next";

import { OneReport } from "./one-report";

export const metadata: Metadata = { title: "Report" };

export default async function Page({ params }: PageProps<"/admin/reports/[id]">) {
  return <OneReport id={(await params).id} />;
}
