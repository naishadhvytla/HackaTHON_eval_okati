import { Shell } from "@/components/shell";
import { ButtonLink } from "@/components/ui/button";

export default function NotFound() {
  return (
    <Shell>
      <div className="flex flex-col items-start gap-4 py-8">
        <h1 className="text-xl font-bold">This page does not exist</h1>
        <p>The address may be mistyped, or the page has moved.</p>
        <ButtonLink href="/home">Go to your first page</ButtonLink>
      </div>
    </Shell>
  );
}
