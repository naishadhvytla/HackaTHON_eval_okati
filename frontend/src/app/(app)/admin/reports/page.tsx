import type { Metadata } from "next";

import { ReportList } from "./report-list";

export const metadata: Metadata = { title: "Reports" };

export default function ReportsPage() {
  return <ReportList />;
}
