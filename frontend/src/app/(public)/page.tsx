import { ButtonLink } from "@/components/ui/button";

import { TryTheRule } from "./try-the-rule";

const STEPS = [
  {
    title: "Two evaluators read the same project",
    text: "Two AI services from different companies get exactly the same text, without names. Neither knows about the other.",
  },
  {
    title: "Fixed rules compare them",
    text: "Seven checks look for missing scores, invented evidence and wrong sums. No AI can skip them or change them.",
  },
  {
    title: "A person decides every doubt",
    text: "If the two differ by more than 5 marks, or anything looks wrong, a judge reads the project and sets the score.",
  },
] as const;

export default function StartPage() {
  return (
    <div className="flex flex-col gap-16 py-6">
      <section className="flex flex-col gap-8">
        <h1 className="max-w-3xl text-2xl font-bold sm:text-3xl">
          Two readings of every hackathon project, and a judge for every doubt
        </h1>
        <TryTheRule />
        <div className="flex flex-wrap gap-3">
          <ButtonLink href="/register">Create an account</ButtonLink>
          <ButtonLink href="/sign-in" look="plain">
            Sign in
          </ButtonLink>
        </div>
      </section>
      <section aria-labelledby="how">
        <h2 id="how" className="mb-6 text-xl font-bold">
          How a project gets its score
        </h2>
        <ol className="grid gap-8 md:grid-cols-3">
          {STEPS.map(({ title, text }, index) => (
            <li key={title} className="flex flex-col gap-2">
              <span aria-hidden="true" className="text-2xl font-bold text-quiet">
                {index + 1}
              </span>
              <h3 className="text-lg font-bold">{title}</h3>
              <p className="max-w-prose">{text}</p>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
