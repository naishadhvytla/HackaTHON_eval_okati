import { Guard } from "@/auth/guard";
import { Shell } from "@/components/shell";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <Shell>
      <Guard>{children}</Guard>
    </Shell>
  );
}
