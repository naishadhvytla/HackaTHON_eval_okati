import { HackathonFrame } from "./frame";

export default async function Layout({ children, params }: LayoutProps<"/organize/[id]">) {
  return <HackathonFrame id={(await params).id}>{children}</HackathonFrame>;
}
