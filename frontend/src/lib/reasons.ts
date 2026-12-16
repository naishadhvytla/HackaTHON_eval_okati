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

/** "CRITERION_GAP:C2" becomes a sentence. Something unknown is shown as it is, never hidden. */
export function reasonInWords(reason: string): string {
  const [code = "", ...rest] = reason.split(":");
  const sentence = REASONS[code];
  if (sentence === undefined) return reason;
  if (rest.length === 0 || sentence.endsWith(".")) return sentence;
  const details = rest.map((part) => DETAILS[part] ?? part).join(", ");
  return `${sentence} (${details}).`;
}
