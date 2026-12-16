import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { answer, renderPage } from "../../../../../tests/person";

import { CorrectionForm } from "./correction-form";
import { review } from "./review.fixture";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("@/api/client", () => ({ api: { POST: post } }));

test("a correction names the score that it replaces, so two people cannot overwrite each other", async () => {
  const user = userEvent.setup();
  post.mockResolvedValue(answer({}));
  renderPage(<CorrectionForm review={review({ state: "FINALIZED", score: "80.5" })} />);
  await user.type(screen.getByLabelText("New score"), "81");
  await user.type(screen.getByLabelText("Reason"), "The second criterion was counted too low.");
  await user.click(screen.getByRole("button", { name: "Correct the score" }));
  const dialog = screen.getByRole("dialog");
  expect(dialog.textContent).toContain("Change the score from 80.5 to 81?");
  await user.click(within(dialog).getByRole("button", { name: "Correct the score" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0]?.[1].body).toEqual({
    previous_score: "80.5",
    new_score: "81",
    justification: "The second criterion was counted too low.",
  });
});
