import { screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import type { Schema } from "@/api/client";

import { answer, renderPage } from "../../../../../tests/person";

import { Result } from "./result";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/api/client", () => ({ api: { GET: get } }));

const RESULT: Schema["ResultView"] = {
  score: "83.5",
  is_corrected: false,
  judge_comment: null,
  criteria: [{ name: "Impact", max_marks: "10", feedback: ["Good.", null] }],
  reviews: [
    { strengths: ["Clear plan"], improvements: [] },
    { strengths: [], improvements: [] },
  ],
};

describe("what a team sees", () => {
  test("the score and the feedback, and that some is missing", async () => {
    get.mockResolvedValue(answer(RESULT));
    renderPage(<Result projectId="p-1" />);
    expect(await screen.findByText("83.5")).toBeDefined();
    expect(screen.getByText("Good.")).toBeDefined();
    expect(screen.getAllByText("No feedback available")).toHaveLength(4);
    expect(screen.queryByText(/corrected/)).toBeNull();
  });

  test("text of an AI is never turned into HTML", async () => {
    const hostile = '<img src=x onerror="alert(1)"> <b>bold</b> [link](https://evil.example)';
    get.mockResolvedValue(
      answer({
        ...RESULT,
        judge_comment: hostile,
        criteria: [{ name: hostile, max_marks: "10", feedback: [hostile, hostile] }],
        reviews: [{ strengths: [hostile], improvements: [hostile] }],
      }),
    );
    const { container } = renderPage(<Result projectId="p-1" />);
    await screen.findByText("83.5");
    expect(container.querySelector("img, b, a, script")).toBeNull();
    expect(container.textContent).toContain(hostile);
  });

  test("a project without a score says why", async () => {
    get.mockResolvedValue(answer({ ...RESULT, score: null, is_corrected: true }));
    renderPage(<Result projectId="p-1" />);
    expect(await screen.findByText(/nothing in it could be read/)).toBeDefined();
    expect(screen.getByText(/was corrected/)).toBeDefined();
  });
});
