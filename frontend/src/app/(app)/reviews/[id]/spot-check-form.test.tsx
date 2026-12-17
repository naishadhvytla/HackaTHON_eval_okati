import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { requests, serve } from "../../../../../tests/fake-api";
import { renderPage } from "../../../../../tests/person";

import { SpotCheckForm } from "./spot-check-form";

vi.mock("@/api/client", async () => (await import("../../../../../tests/fake-api")).client);

const ROUTE = "POST /reviews/{job_id}/spot-check";

test("a judge who disagrees says what is wrong; a note is not sent with a yes", async () => {
  const user = userEvent.setup();
  serve({ [ROUTE]: {} });
  renderPage(<SpotCheckForm jobId="j-1" />);
  const send = screen.getByRole("button", { name: "Send my answer" });
  expect(send).toHaveProperty("disabled", true);
  await user.click(screen.getByLabelText("No, it should be different"));
  await user.type(screen.getByLabelText(/^What is wrong/), "Too high by ten.");
  await user.click(send);
  await waitFor(() => expect(requests(ROUTE)).toHaveLength(1));
  expect(requests(ROUTE)[0]?.body).toEqual({ agrees: false, note: "Too high by ten." });
  await user.click(screen.getByLabelText("Yes, I agree with it"));
  await user.click(send);
  await waitFor(() => expect(requests(ROUTE)).toHaveLength(2));
  expect(requests(ROUTE)[1]?.body).toEqual({ agrees: true, note: null });
});
