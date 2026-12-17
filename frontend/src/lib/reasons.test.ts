import { readFileSync } from "node:fs";

import { describe, expect, test } from "vitest";

import { checkInWords, reasonInWords } from "./reasons";

describe("reasons in plain words", () => {
  test.each([
    ["D_ABOVE_THRESHOLD", "The two totals differ by more than 5 marks."],
    ["CRITERION_GAP", "The evaluators are far apart on one criterion."],
    ["CRITERION_GAP:C2", "The evaluators are far apart on one criterion (C2)."],
    ["EVALUATOR_B_FAILED:TIMEOUT", "Evaluator B did not answer (it took too long)."],
    ["EVIDENCE_INCOMPLETE:F1:CORRUPT", "The evaluators did not see everything (F1, it is damaged)."],
  ])("%s", (code, sentence) => {
    expect(reasonInWords(code)).toBe(sentence);
  });

  test("a code that is new here is shown and not hidden", () => {
    expect(reasonInWords("SOMETHING_NEW:X")).toBe("SOMETHING_NEW:X");
  });

  test("every check of the server has its words", () => {
    const source = readFileSync("../backend/app/verification/gates.py", "utf-8");
    const names = /GATE_NAMES: Final = \(([^)]*)\)/.exec(source)?.[1] ?? "";
    const checks = [...names.matchAll(/"(\w+)"/g)].map(([, name]) => name!);
    expect(checks).toHaveLength(7);
    expect(checks.filter((name) => checkInWords(name) === name)).toEqual([]);
  });

  test("every reason that the server can give has its words", () => {
    const source = readFileSync("../backend/app/verification/reasons.py", "utf-8");
    const decisions = source.slice(source.indexOf("# Decision reasons"), source.indexOf("@dataclass"));
    const codes = [...decisions.matchAll(/^ {4}([A-Z_]+) = /gm)].map(([, code]) => code!);
    expect(codes.length).toBeGreaterThan(15);
    expect(codes.filter((code) => reasonInWords(code) === code)).toEqual([]);
  });
});
