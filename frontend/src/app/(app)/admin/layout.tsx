import { Guard } from "@/auth/guard";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <Guard roles={["ADMINISTRATOR"]}>{children}</Guard>;
}
