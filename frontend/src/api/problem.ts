import type { components } from "./schema";

type ErrorCode = components["schemas"]["ErrorCode"];
type FieldProblem = components["schemas"]["FieldProblem"];

/** Why a request did not work, in words for the person. */
export class ApiProblem extends Error {
  constructor(
    readonly code: ErrorCode | "UNREACHABLE" | "UNEXPECTED",
    readonly status: number,
    message: string,
    readonly fields: readonly FieldProblem[] = [],
    /** The number under which the server has logged it. */
    readonly requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiProblem";
  }

  messageFor(field: string): string | undefined {
    return this.fields.find((problem) => problem.field === field)?.message;
  }
}

export function problemFrom(error: unknown): ApiProblem {
  if (error instanceof ApiProblem) return error;
  // This is how a browser reports that a request did not get through.
  if (!(error instanceof TypeError)) {
    return new ApiProblem(
      "UNEXPECTED",
      0,
      "Something went wrong on this page. Load it again and try once more.",
    );
  }
  return new ApiProblem(
    "UNREACHABLE",
    0,
    "The server cannot be reached. Check your connection and try again.",
  );
}

function isErrorResponse(value: unknown): value is components["schemas"]["ErrorResponse"] {
  return typeof value === "object" && value !== null && "error" in value;
}

interface Answer<T> {
  data?: T;
  error?: unknown;
  response: Response;
}

/** The data of an answer, or an ApiProblem. */
export async function unwrap<T>(request: Promise<Answer<T>>): Promise<T> {
  let answer: Answer<T>;
  try {
    answer = await request;
  } catch (error) {
    throw problemFrom(error);
  }
  if (answer.response.ok) return answer.data as T;
  if (isErrorResponse(answer.error)) {
    const { code, message, fields, request_id } = answer.error.error;
    throw new ApiProblem(code, answer.response.status, message, fields, request_id);
  }
  throw new ApiProblem("INTERNAL", answer.response.status, "Something went wrong on our side.");
}
