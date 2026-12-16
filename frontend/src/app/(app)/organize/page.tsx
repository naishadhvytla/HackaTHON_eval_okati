import type { Metadata } from "next";

import { OwnHackathons } from "./own-hackathons";

export const metadata: Metadata = { title: "Organize" };

export default function OrganizePage() {
  return <OwnHackathons />;
}
