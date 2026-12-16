import { screen, waitFor, within } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { answer, refusal, renderPage } from "../../../../../tests/person";

import { DecisionForm } from "./decision-form";
import { review } from "./review.fixture";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("@/api/client", () => ({ api: { POST: post } }));

const REASON = "I read the whole project myself.";
const decideButton = () => screen.getAllByRole("button", { name: "Decide" })[0]!;

async function confirm(user: UserEvent) {
  await user.click(decideButton());
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Decide" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue(answer(review({ state: "FINALIZED" })));
});

describe("the decision of a judge", () => {
  test("needs a score and a reason of 30 characters", async () => {
    const user = userEvent.setup();
    renderPage(<DecisionForm review={review()} />);
    await user.type(screen.getByLabelText("Final score"), "84.5");
    await user.type(screen.getByLabelText("Reason for this score"), `${"x".repeat(29)}   `);
    expect(decideButton()).toHaveProperty("disabled", true);
    await user.clear(screen.getByLabelText("Reason for this score"));
    await user.type(screen.getByLabelText("Reason for this score"), REASON);
    expect(decideButton()).toHaveProperty("disabled", false);
    await user.clear(screen.getByLabelText("Final score"));
    expect(decideButton()).toHaveProperty("disabled", true);
  });

  test("sends exactly what was typed, and only after a second press", async () => {
    const user = userEvent.setup();
    renderPage(<DecisionForm review={review()} />);
    await user.type(screen.getByLabelText("Final score"), "84.5");
    await user.type(screen.getByLabelText("Reason for this score"), REASON);
    await user.type(screen.getByLabelText("Notes for the organizer (optional)"), "Ask them.");
    await user.click(decideButton());
    expect(post).not.toHaveBeenCalled();
    await confirm(user);
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(post.mock.calls[0]?.[1].body).toEqual({
      final_score: "84.5",
      criterion_scores: null,
      justification: REASON,
      student_comment: "",
      judge_notes: "Ask them.",
    });
  });

  // 0.1 + 0.2 is not 0.3 for a browser. Here it has to be.
  test("adds up the marks of the criteria exactly", async () => {
    const user = userEvent.setup();
    renderPage(<DecisionForm review={review()} />);
    await user.click(screen.getByLabelText("Give marks for each criterion"));
    await user.type(screen.getByLabelText("Idea"), "50.1");
    expect(screen.getByLabelText("Final score")).toHaveProperty("value", "");
    await user.type(screen.getByLabelText("Impact"), "30.2");
    expect(screen.getByLabelText("Final score")).toHaveProperty("value", "80.3");
    await user.type(screen.getByLabelText("Reason for this score"), REASON);
    await confirm(user);
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(post.mock.calls[0]?.[1].body).toMatchObject({
      final_score: "80.3",
      criterion_scores: { C1: "50.1", C2: "30.2" },
    });
  });

  test("points out a score that is not between the two evaluators", async () => {
    const user = userEvent.setup();
    renderPage(<DecisionForm review={review()} />);
    const warning = "This score is not between those of the two evaluators.";
    await user.type(screen.getByLabelText("Reason for this score"), REASON);
    for (const [score, isOutside] of [
      ["80", false],
      ["85.01", false],
      ["79.9", true],
      ["85.1", true],
    ] as const) {
      await user.clear(screen.getByLabelText("Final score"));
      await user.type(screen.getByLabelText("Final score"), score);
      await user.click(decideButton());
      expect(screen.queryByText(warning) !== null, score).toBe(isOutside);
      await user.click(screen.getByRole("button", { name: "Cancel" }));
    }
  });

  test("can leave a project without a score only if nothing in it could be read", async () => {
    const user = userEvent.setup();
    const none = "There is nothing to score, so this project stays without a score.";
    const { unmount } = renderPage(<DecisionForm review={review()} />);
    expect(screen.queryByLabelText(none)).toBeNull();
    unmount();
    renderPage(<DecisionForm review={review({ reasons: ["UNSUPPORTED"], sa: null, sb: null })} />);
    await user.click(screen.getByLabelText(none));
    await user.type(screen.getByLabelText("Reason for this score"), REASON);
    await confirm(user);
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(post.mock.calls[0]?.[1].body).toMatchObject({
      final_score: null,
      criterion_scores: null,
    });
  });

  test("shows why the server refused, and keeps what was typed", async () => {
    const user = userEvent.setup();
    const message = "Somebody else has decided already.";
    post.mockResolvedValue(refusal("CONFLICT", message, 409));
    renderPage(<DecisionForm review={review()} />);
    await user.type(screen.getByLabelText("Final score"), "84.5");
    await user.type(screen.getByLabelText("Reason for this score"), REASON);
    await confirm(user);
    expect((await screen.findAllByRole("alert"))[0]!.textContent).toContain(message);
    expect(screen.getByLabelText("Reason for this score")).toHaveProperty("value", REASON);
  });
});
