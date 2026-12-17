import { describe, expect, test } from "vitest";

import { ApiProblem, problemFrom, unwrap } from "./problem";

const REFUSED = {
  error: {
    code: "CONFLICT" as const,
    message: "Please fill in: abstract.",
    fields: [{ field: "abstract", message: "Please fill this in." }],
    request_id: "r-1",
  },
};

describe("errors of the API", () => {
  test("keep their message and their fields", async () => {
    const answer = Promise.resolve({ error: REFUSED, response: new Response(null, { status: 409 }) });
    const problem = await unwrap(answer).catch((error: unknown) => error);
    expect(problem).toBeInstanceOf(ApiProblem);
    expect(problem).toMatchObject({ code: "CONFLICT", status: 409, message: REFUSED.error.message });
    expect((problem as ApiProblem).messageFor("abstract")).toBe("Please fill this in.");
    expect((problem as ApiProblem).messageFor("title")).toBeUndefined();
  });

  test("say so if the server cannot be reached", async () => {
    const problem = await unwrap(Promise.reject(new TypeError("Failed to fetch"))).catch(
      (error: unknown) => error,
    );
    expect(problem).toMatchObject({ code: "UNREACHABLE", status: 0 });
    expect((problem as ApiProblem).message).toContain("cannot be reached");
  });

  test("never show an answer that is not ours", async () => {
    const answer = Promise.resolve({ error: "<html>", response: new Response(null, { status: 502 }) });
    const problem = await unwrap(answer).catch((error: unknown) => error);
    expect(problem).toMatchObject({ code: "INTERNAL", status: 502 });
    expect((problem as ApiProblem).message).not.toContain("html");
  });

  test("an answer without content is no error", async () => {
    await expect(
      unwrap(Promise.resolve({ response: new Response(null, { status: 204 }) })),
    ).resolves.toBeUndefined();
  });

  test("any other error is turned into a problem once", () => {
    const first = problemFrom(new Error("x"));
    expect(first.message).not.toContain("connection");
    expect(problemFrom(first)).toBe(first);
  });
});
