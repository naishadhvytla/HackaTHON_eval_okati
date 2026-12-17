import { distance, isAbove } from "@/lib/decimal";

export { distance };

interface GaugeProps {
  a: string | null;
  b: string | null;
  d: string | null;
  threshold: string;
  /** The end of the scale: 100 for a whole project, less for one criterion. */
  max?: string;
}

const WIDTH = 1000;
// The picture shrinks on a phone, so its letters have to be larger there.
const SCORE = "text-[26px] font-bold max-sm:text-[46px]";
const MARGIN = 64; // room for the numbers at both ends

function position(value: string, max: string): number {
  // Only for drawing. Nothing is decided with this number.
  return MARGIN + (Number(value) / Number(max)) * (WIDTH - 2 * MARGIN);
}

function inWords({ a, b, d, threshold }: GaugeProps): string {
  const gave = (name: string, score: string | null) =>
    `valuator ${name} gave ${score ?? "no usable score"}`;
  const readings = `E${gave("A", a)}, e${gave("B", b)}.`;
  if (d === null) return `${readings} They cannot be compared.`;
  const verdict = isAbove(d, threshold) ? "more than" : "within";
  return `${readings} They differ by ${d} marks, ${verdict} the ${threshold} allowed.`;
}

/**
 * Two readings on one scale, and the distance between them.
 *
 * A points down and B points up, so they can be told apart without their colours.
 */
export function Gauge(props: GaugeProps) {
  const { a, b, d, threshold, max = "100" } = props;
  const isWide = d !== null && isAbove(d, threshold);
  const xa = a === null ? null : position(a, max);
  const xb = b === null ? null : position(b, max);
  return (
    <svg
      role="img"
      aria-label={inWords(props)}
      viewBox={`0 0 ${WIDTH} 160`}
      className="block w-full overflow-visible"
    >
      <g className="stroke-line" strokeWidth="2">
        {Array.from({ length: 21 }, (_, index) => {
          const x = MARGIN + (index * (WIDTH - 2 * MARGIN)) / 20;
          const half = index % 2 === 0 ? 14 : 7;
          return <line key={index} x1={x} x2={x} y1={75 - half} y2={75 + half} />;
        })}
        <line x1={MARGIN} x2={WIDTH - MARGIN} y1="75" y2="75" />
      </g>
      <g className="fill-quiet text-[18px] max-sm:hidden">
        <text x={MARGIN - 14} y="81" textAnchor="end">
          0
        </text>
        <text x={WIDTH - MARGIN + 14} y="81">
          {max}
        </text>
      </g>
      {xa !== null && xb !== null && (
        <rect
          x={Math.min(xa, xb)}
          y="67"
          width={Math.max(Math.abs(xa - xb), 2)}
          height="16"
          className={isWide ? "fill-alert" : "fill-human"}
        />
      )}
      {xa !== null && (
        <g className="fill-reading-a">
          <path d={`M ${xa} 64 l -13 -24 h 26 z`} />
          <text x={xa} y="30" textAnchor="middle" className={SCORE}>
            A {a}
          </text>
        </g>
      )}
      {xb !== null && (
        <g className="fill-reading-b">
          <path d={`M ${xb} 86 l -13 24 h 26 z`} />
          <text x={xb} y="148" textAnchor="middle" dominantBaseline="auto" className={SCORE}>
            B {b}
          </text>
        </g>
      )}
    </svg>
  );
}
