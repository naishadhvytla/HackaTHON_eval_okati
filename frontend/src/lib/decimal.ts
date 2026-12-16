/** Exact arithmetic for marks. Browsers calculate 85.01 - 80 as 5.010000000000005. */

const NUMBER = /^(\d+)(?:\.(\d+))?$/;

function places(value: string): number {
  return NUMBER.exec(value)?.[2]?.length ?? 0;
}

/** The value as a whole number of units of 10^-count. */
function units(value: string, count: number): bigint {
  const match = NUMBER.exec(value);
  if (match === null) throw new RangeError("not a plain number");
  return BigInt(`${match[1]}${(match[2] ?? "").padEnd(count, "0")}`);
}

function plain(value: bigint, count: number, minimumPlaces: number): string {
  const digits = value.toString().padStart(count + 1, "0");
  const split = digits.length - count;
  const part = digits.slice(split).replace(/0+$/, "").padEnd(minimumPlaces, "0");
  return `${digits.slice(0, split)}${part === "" ? "" : `.${part}`}`;
}

/** The distance between two marks, with at least two places. */
export function distance(a: string, b: string): string {
  const count = Math.max(places(a), places(b));
  const difference = units(a, count) - units(b, count);
  return plain(difference < 0n ? -difference : difference, count, 2);
}

export function sum(values: readonly string[]): string {
  const count = Math.max(0, ...values.map(places));
  return plain(
    values.reduce((total, value) => total + units(value, count), 0n),
    count,
    0,
  );
}

export function isAbove(value: string, limit: string): boolean {
  const count = Math.max(places(value), places(limit));
  return units(value, count) > units(limit, count);
}

export function isSame(a: string, b: string): boolean {
  return !isAbove(a, b) && !isAbove(b, a);
}

export function isNumber(value: string): boolean {
  return NUMBER.test(value);
}
