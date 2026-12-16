const FORMAT = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZoneName: "short",
});

/** In the timezone of the person, which is named: teams may sit in several. */
export function moment(value: string): string {
  return FORMAT.format(new Date(value));
}

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** How much time is left, roughly. Null once it is over. */
export function timeLeft(deadline: string, now: Date): string | null {
  const left = new Date(deadline).getTime() - now.getTime();
  if (left <= 0) return null;
  const [size, unit] = left >= 2 * DAY ? [DAY, "days"] : left >= 2 * HOUR ? [HOUR, "hours"] : [MINUTE, "minutes"];
  const count = Math.max(1, Math.floor(left / size));
  return `${count} ${count === 1 ? unit.slice(0, -1) : unit}`;
}
