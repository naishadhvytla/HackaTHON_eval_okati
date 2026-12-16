import { Guard } from "@/auth/guard";

export default function JudgeLayout({ children }: { children: React.ReactNode }) {
  return <Guard roles={["JUDGE"]}>{children}</Guard>;
}
