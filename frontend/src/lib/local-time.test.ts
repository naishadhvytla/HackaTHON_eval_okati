import { expect, test } from "vitest";

import { changedTime, fromField, toField } from "./local-time";

test("a time survives the way through the field, in any timezone", () => {
  expect(fromField(toField("2026-12-17T12:34:00Z"))).toBe("2026-12-17T12:34:00.000Z");
  expect(fromField(toField("2027-07-01T23:59:00+05:30"))).toBe("2027-07-01T18:29:00.000Z");
});

test("an empty field means no time", () => {
  expect(toField(null)).toBe("");
  expect(fromField("")).toBeNull();
});

test("a time that nobody touched stays exactly as it is, with its seconds", () => {
  const stored = "2026-12-17T12:34:56.789Z";
  expect(changedTime(toField(stored), stored)).toBe(stored);
  expect(changedTime("2026-12-18T10:00", stored)).toBe(fromField("2026-12-18T10:00"));
  expect(changedTime("", stored)).toBeNull();
  expect(changedTime("", null)).toBeNull();
});
