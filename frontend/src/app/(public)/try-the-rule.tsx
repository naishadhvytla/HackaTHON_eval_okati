"use client";

import { useEffect, useId, useRef, useState } from "react";

import { Gauge, distance } from "@/components/gauge";
import { announce } from "@/lib/announce";
import { isAbove } from "@/lib/decimal";

const THRESHOLD = "5.00";

/** The rule itself, to try out. The real one is applied by the server. */
export function TryTheRule() {
  const [a, setA] = useState("80");
  const [b, setB] = useState("85");
  const id = useId();
  const d = distance(a, b);
  const verdict = isAbove(d, THRESHOLD)
    ? "That is more than 5, so a judge decides."
    : "That is at most 5, so the score can be their average.";
  const last = useRef(d);
  useEffect(() => {
    if (last.current === d) return;
    last.current = d;
    // Once the slider rests, not at every step.
    const timer = setTimeout(() => announce(`${d} marks apart. ${verdict}`), 700);
    return () => clearTimeout(timer);
  }, [d, verdict]);
  return (
    <div className="rounded-lg bg-field p-4 sm:p-8">
      <Gauge a={a} b={b} d={d} threshold={THRESHOLD} />
      <div className="mt-6 grid gap-6 md:grid-cols-[1fr_1fr_1.2fr] md:items-end">
        {(
          [
            ["A", a, setA, "accent-reading-a"],
            ["B", b, setB, "accent-reading-b"],
          ] as const
        ).map(([name, value, set, look]) => (
          <div key={name} className="flex flex-col gap-1">
            <label htmlFor={`${id}-${name}`} className="font-semibold">
              Evaluator {name} gives {value}
            </label>
            <input
              id={`${id}-${name}`}
              type="range"
              min="0"
              max="100"
              step="0.5"
              value={value}
              onChange={(event) => set(event.target.value)}
              className={`h-11 w-full ${look}`}
            />
          </div>
        ))}
        <p className="text-lg">
          <strong>{d} marks apart.</strong> {verdict}
        </p>
      </div>
    </div>
  );
}
