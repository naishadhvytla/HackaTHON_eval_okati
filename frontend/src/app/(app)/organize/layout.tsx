import { Guard } from "@/auth/guard";

export default function OrganizeLayout({ children }: { children: React.ReactNode }) {
  return <Guard roles={["ORGANIZER"]}>{children}</Guard>;
}
