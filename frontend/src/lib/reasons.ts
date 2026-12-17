/** Why a project needs a judge, in plain words. The codes come from the server's fixed rules. */

const REASONS: Record<string, string> = {
  D_ABOVE_THRESHOLD: "The two totals differ by more than 5 marks.",
  CRITERION_GAP: "The evaluators are far apart on one criterion",
  INJECTION_PRESCAN: "The project has text that tries to influence the evaluators.",
  INJECTION_FLAG_A: "Evaluator A reports an attempt to influence it.",
  INJECTION_FLAG_B: "Evaluator B reports an attempt to influence it.",
  EVALUATOR_A_MISSING: "There is no answer of evaluator A.",
  EVALUATOR_B_MISSING: "There is no answer of evaluator B.",
  EVALUATOR_A_FAILED: "Evaluator A did not answer",
  EVALUATOR_B_FAILED: "Evaluator B did not answer",
  EVALUATOR_A_INVALID: "The answer of evaluator A broke the rules, so it does not count.",
  EVALUATOR_B_INVALID: "The answer of evaluator B broke the rules, so it does not count.",
  DATA_INCONSISTENT: "The stored data of the two evaluators do not fit together.",
  ARITHMETIC_NOT_EXACT: "The scores could not be compared exactly.",
  UNSUPPORTED: "Nothing in this project could be read, so no AI has scored it.",
  BUDGET_CAP: "The budget for the AI services is used up, so no AI has scored it.",
  EVIDENCE_INCOMPLETE: "The evaluators did not see everything",
  VERIFICATION_MISSING: "The evaluation did not finish, so there is no AI score.",
  QUOTE_NOT_FOUND: "An evaluator quotes words that are not in the evidence it names",
  WEAK_EVIDENCE: "An evaluator finds too little evidence for an important criterion",
  NEAR_CUT_OFF: "The average is close to a limit that matters.",
  EXTENSION_FAILED: "An extra check did not work",
  AUTO_FINALIZATION_DISABLED: "Scoring without a judge is switched off at the moment.",
};

const DETAILS: Record<string, string> = {
  TIMEOUT: "it took too long",
  TRANSPORT: "the connection broke",
  RATE_LIMITED: "the service was overloaded",
  PROVIDER_ERROR: "the service had a problem",
  CLIENT_ERROR: "the service refused the request",
  RECOVERY_EXHAUSTED: "our system stopped several times",
  REPOSITORY: "the GitHub repository",
  NOT_FOUND: "it does not exist or is private",
  UNAVAILABLE: "it could not be reached",
  TOO_LARGE: "it is too large",
  TRUNCATED: "the text was too long and was cut",
  MOSTLY_IMAGES: "it is mostly pictures",
  ENCRYPTED: "it has a password",
  CORRUPT: "it is damaged",
  EMPTY: "it is empty",
  TIMED_OUT: "reading it took too long",
};

const CHECKS: Record<string, string> = {
  schema: "the answer has the agreed form",
  rubric_version: "it uses this rubric",
  criteria_set: "every criterion is scored once",
  score_range: "no score is below 0 or above the marks",
  evidence: "the evidence it names exists",
  justification: "every score has a reason",
  total: "the total is the sum of the scores",
};

/** What one of the seven checks looks for. */
export function checkInWords(name: string): string {
  return CHECKS[name] ?? name;
}

/** "CRITERION_GAP:C2" becomes a sentence. Something unknown is shown as it is, never hidden. */
export function reasonInWords(reason: string): string {
  const [code = "", ...rest] = reason.split(":");
  const sentence = REASONS[code];
  if (sentence === undefined) return reason;
  if (sentence.endsWith(".")) return sentence;
  if (rest.length === 0) return `${sentence}.`;
  const details = rest.map((part) => DETAILS[part] ?? part).join(", ");
  return `${sentence} (${details}).`;
}
