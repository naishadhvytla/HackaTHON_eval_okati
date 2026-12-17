/** The numbers of a benchmark run, as backend/app/reports/benchmark.py stores them. */

export const TARGETS = {
  mean_absolute_error: {
    name: "Mean distance to the human score",
    needed: "at most 5.0",
    isShare: false,
  },
  within_5: { name: "Within 5 marks of the human score", needed: "at least 80%", isShare: true },
  rank_correlation: { name: "Same order as the people", needed: "at least 0.80", isShare: false },
  agreed_but_wrong: {
    name: "Evaluators agree, but are more than 10 marks off",
    needed: "at most 10%",
    isShare: true,
  },
  injections_caught: {
    name: "Attempts to influence them that went to a judge",
    needed: "100%",
    isShare: true,
  },
} as const;

type Key = keyof typeof TARGETS;

interface Metrics {
  graded: number;
  scored: number;
  adversarial: number;
  obstacles: string[];
  targets: { key: Key; value: string | null; is_met: boolean }[];
}

/** Null if the stored numbers have another form: then nothing is shown instead of something wrong. */
export function metricsOf(stored: Record<string, unknown>): Metrics | null {
  const { graded, scored, adversarial, obstacles, targets } = stored;
  const hasNumbers = [graded, scored, adversarial].every((value) => typeof value === "number");
  if (!hasNumbers || !Array.isArray(obstacles) || !Array.isArray(targets)) return null;
  const isKnown = targets.every(
    (target: { key?: unknown }) => typeof target.key === "string" && target.key in TARGETS,
  );
  return isKnown ? (stored as unknown as Metrics) : null;
}

/** "0.105" is "10.5%". It moves the point in the text, so nothing is rounded. */
export function percent(share: string): string {
  const match = /^([01])\.(\d{2})(\d*)$/.exec(share);
  if (match === null) return share;
  const [, whole, hundredths, rest] = match;
  const before = String(Number(`${whole}${hundredths}`));
  return `${before}${/[1-9]/.test(rest ?? "") ? `.${rest}` : ""}%`;
}
