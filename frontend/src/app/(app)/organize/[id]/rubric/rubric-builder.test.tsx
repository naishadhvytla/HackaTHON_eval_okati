import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import type { Schema } from "@/api/client";

import { answer, refusal, renderPage } from "../../../../../../tests/person";

import { RubricBuilder } from "./rubric-builder";

const { post, put } = vi.hoisted(() => ({ post: vi.fn(), put: vi.fn() }));
vi.mock("@/api/client", () => ({ api: { POST: post, PUT: put } }));

const criterion = (id: string, marks: string) => ({
  criterion_id: id,
  name: `Criterion ${id}`,
  description: "",
  max_marks: marks,
  bands: [],
});

const DRAFT: Schema["RubricView"] = {
  id: "r-1",
  version: "2",
  state: "DRAFT",
  criteria: [criterion("C1", "60"), criterion("C3", "40")],
  total: "100",
  fingerprint: "f".repeat(64),
  approved_at: null,
};

const onChange = vi.fn(async () => {});
const onApproved = vi.fn(async () => {});
const build = (draft?: Schema["RubricView"]) =>
  renderPage(
    <RubricBuilder
      hackathonId="h-1"
      start={draft}
      draft={draft}
      onChange={onChange}
      onApproved={onApproved}
    />,
  );
const approve = () => screen.getAllByRole("button", { name: "Approve this version" })[0]!;

beforeEach(() => vi.clearAllMocks());

describe("the rubric builder", () => {
  test("approves exactly the version that is on the screen", async () => {
    const user = userEvent.setup();
    post.mockResolvedValue(answer({ ...DRAFT, state: "APPROVED" }));
    build(DRAFT);
    await user.click(approve());
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Approve this version" }));
    await waitFor(() => expect(onApproved).toHaveBeenCalledTimes(1));
    expect(post.mock.calls[0]?.[1].body).toEqual({ fingerprint: DRAFT.fingerprint });
  });

  test("a change has to be saved before it can be approved", async () => {
    const user = userEvent.setup();
    const changed = { ...DRAFT, fingerprint: "e".repeat(64) };
    put.mockResolvedValue(answer(changed));
    post.mockResolvedValue(answer(changed));
    build(DRAFT);
    await user.type(screen.getAllByLabelText("Criterion")[0]!, " new");
    expect(approve()).toHaveProperty("disabled", true);
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    await waitFor(() => expect(approve()).toHaveProperty("disabled", false));
    await user.click(approve());
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Approve this version" }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(post.mock.calls[0]?.[1].body).toEqual({ fingerprint: changed.fingerprint });
  });

  test.each([
    ["99.99", "Total: 99.99 of 100"],
    ["40.1", "Total: 100.1 of 100"],
    ["", "Total: some marks are missing or are not numbers"],
  ])("with %s marks it says the total and cannot be approved", async (marks, total) => {
    const user = userEvent.setup();
    const value = marks === "99.99" ? "39.99" : marks;
    build(DRAFT);
    const field = screen.getAllByLabelText("Marks")[1]!;
    await user.clear(field);
    if (value !== "") await user.type(field, value);
    expect(screen.getByText(/^Total:/).textContent).toBe(total);
    expect(approve()).toHaveProperty("disabled", true);
  });

  test("gives a new criterion an ID that is free", async () => {
    const user = userEvent.setup();
    build(DRAFT);
    await user.click(screen.getByRole("button", { name: "Add a criterion" }));
    expect(screen.getAllByLabelText("Short ID")[2]).toHaveProperty("value", "C4");
    await user.click(screen.getByRole("button", { name: "Remove this criterion: Criterion C1" }));
    expect(screen.getAllByLabelText("Short ID").map((field) => (field as HTMLInputElement).value))
      .toEqual(["C3", "C4"]);
  });

  test("shows a mistake at the criterion that has it", async () => {
    const user = userEvent.setup();
    put.mockResolvedValue(
      refusal("VALIDATION_FAILED", "Not valid.", 422, [
        { field: "criteria.1.max_marks", message: "At most two decimals." },
      ]),
    );
    build(DRAFT);
    await user.type(screen.getAllByLabelText("Marks")[1]!, ".001");
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    await waitFor(() =>
      expect(screen.getAllByLabelText("Marks")[1]!.getAttribute("aria-invalid")).toBe("true"),
    );
    expect(approve()).toHaveProperty("disabled", true);
  });

  test("what was typed while saving has to be saved again before it can be approved", async () => {
    const user = userEvent.setup();
    const { promise, resolve } = Promise.withResolvers<unknown>();
    put.mockReturnValue(promise);
    build(DRAFT);
    const name = screen.getAllByLabelText("Criterion")[0]!;
    await user.type(name, " one");
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    await user.type(name, " two");
    await act(async () => resolve(answer(DRAFT)));
    expect(approve()).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Save the draft" })).toHaveProperty("disabled", false);
  });
});
