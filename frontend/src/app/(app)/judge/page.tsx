import type { Metadata } from "next";

import { Queue } from "./queue";

export const metadata: Metadata = { title: "Judge" };

export default function JudgePage() {
  return <Queue />;
}
