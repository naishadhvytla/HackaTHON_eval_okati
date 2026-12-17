/** Between the API's times and the browser's field for date and time, which knows no timezone. */

export function toField(value: string | null): string {
  if (value === null) return "";
  const date = new Date(value);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

/** What to send for a field. An untouched time stays as it is: the field does not know its seconds. */
export function changedTime(value: string, stored: string | null): string | null {
  return value === toField(stored) ? stored : fromField(value);
}

export function fromField(value: string): string | null {
  return value === "" ? null : new Date(value).toISOString();
}
