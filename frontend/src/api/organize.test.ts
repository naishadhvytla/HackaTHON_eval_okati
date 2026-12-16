import { beforeEach, describe, expect, test, vi } from "vitest";

import { answer, refusal } from "../../tests/person";

import { releaseResults, startEvaluations } from "./organize";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("./client", () => ({ api: { POST: post } }));

beforeEach(() => vi.clearAllMocks());

describe("large hackathons", () => {
  test("are started in several requests", async () => {
    post
      .mockResolvedValueOnce(answer({ started: 200, remaining: 50 }, 202))
      .mockResolvedValueOnce(answer({ started: 50, remaining: 0 }, 202));
    expect(await startEvaluations("h")).toBe(250);
    expect(post).toHaveBeenCalledTimes(2);
  });

  test("are released until nothing more is ready", async () => {
    post
      .mockResolvedValueOnce(answer({ released: 200, waiting: 30 }))
      .mockResolvedValueOnce(answer({ released: 25, waiting: 5 }))
      .mockResolvedValueOnce(answer({ released: 0, waiting: 5 }));
    expect(await releaseResults("h")).toEqual({ released: 225, waiting: 5 });
  });

  test("never ask without end", async () => {
    post.mockResolvedValue(answer({ started: 0, remaining: 5 }, 202));
    expect(await startEvaluations("h")).toBe(0);
    expect(post).toHaveBeenCalledTimes(1);
  });

  test("a refusal is passed on", async () => {
    post.mockResolvedValue(refusal("CONFLICT", "Approve a rubric first.", 409));
    await expect(startEvaluations("h")).rejects.toThrow("Approve a rubric first.");
  });
});
