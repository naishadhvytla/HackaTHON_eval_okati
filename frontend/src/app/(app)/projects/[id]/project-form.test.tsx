import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import type { Schema } from "@/api/client";

import { answer, refusal, renderPage } from "../../../../../tests/person";

import { ProjectForm } from "./project-form";

const { post, put } = vi.hoisted(() => ({ post: vi.fn(), put: vi.fn() }));
vi.mock("@/api/client", () => ({ api: { POST: post, PUT: put } }));

const PROJECT: Schema["SubmissionView"] = {
  id: "p-1",
  hackathon_id: "h-1",
  team_id: "t-1",
  state: "DRAFT",
  submitted_at: null,
  updated_at: "2026-12-17T10:00:00Z",
  title: "Queue Helper",
  abstract: null,
  alignment: null,
  technologies: null,
  github_url: null,
  demo_url: null,
  files: [],
};

beforeEach(() => vi.clearAllMocks());

describe("the project form", () => {
  test("saves every field and says which version it is based on", async () => {
    const user = userEvent.setup();
    put.mockResolvedValue(answer({ ...PROJECT, updated_at: "2026-12-17T11:00:00Z" }));
    renderPage(<ProjectForm project={PROJECT} />);
    await user.type(screen.getByLabelText("Abstract"), "Shorter queues.");
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    expect(await screen.findByText("Your draft is saved.")).toBeDefined();
    const first = put.mock.calls[0]?.[1].body;
    expect(first).toMatchObject({
      title: "Queue Helper",
      abstract: "Shorter queues.",
      github_url: "",
      based_on: "2026-12-17T10:00:00Z",
    });
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    await waitFor(() => expect(put).toHaveBeenCalledTimes(2));
    expect(put.mock.calls[1]?.[1].body.based_on).toBe("2026-12-17T11:00:00Z");
  });

  test("shows a mistake next to its field", async () => {
    const user = userEvent.setup();
    const message = "Enter an address like https://example.org/demo.";
    put.mockResolvedValue(
      refusal("VALIDATION_FAILED", "Some of the information is missing or not valid.", 422, [
        { field: "demo_url", message },
      ]),
    );
    renderPage(<ProjectForm project={PROJECT} />);
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    const field = screen.getByLabelText("Demo (optional)");
    await waitFor(() => expect(field.getAttribute("aria-invalid")).toBe("true"));
    const described = field.getAttribute("aria-describedby")?.split(" ") ?? [];
    expect(described.map((id) => document.getElementById(id)?.textContent)).toContain(message);
    expect(screen.queryByText("Your draft is saved.")).toBeNull();
  });

  test("submits only with the consent of the team, and what is on the screen", async () => {
    const user = userEvent.setup();
    put.mockResolvedValue(answer(PROJECT));
    post.mockResolvedValue(answer({ ...PROJECT, state: "SUBMITTED" }));
    renderPage(<ProjectForm project={PROJECT} />);
    const submit = screen.getByRole("button", { name: "Submit the project" });
    expect(submit).toHaveProperty("disabled", true);
    await user.click(screen.getByLabelText("Everyone in our team agrees to this."));
    await user.type(screen.getByLabelText("Title"), " 2");
    await user.click(submit);
    expect(post).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Submit the project" }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(put.mock.calls[0]?.[1].body.title).toBe("Queue Helper 2");
    expect(post.mock.calls[0]?.[1].body).toEqual({ consent: true });
  });

  test("nothing is submitted if saving fails", async () => {
    const user = userEvent.setup();
    put.mockResolvedValue(refusal("CONFLICT", "The deadline has passed.", 409));
    renderPage(<ProjectForm project={PROJECT} />);
    await user.click(screen.getByLabelText("Everyone in our team agrees to this."));
    await user.click(screen.getByRole("button", { name: "Submit the project" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Submit the project" }));
    expect((await screen.findByRole("alert")).textContent).toContain("The deadline has passed.");
    expect(post).not.toHaveBeenCalled();
  });

  test("uploads files one after the other, and stops at the first that is refused", async () => {
    const user = userEvent.setup({ applyAccept: false });
    post
      .mockResolvedValueOnce(answer({}, 201))
      .mockResolvedValueOnce(refusal("VALIDATION_FAILED", "The file is empty.", 422));
    renderPage(<ProjectForm project={PROJECT} />);
    const files = ["a.md", "b.md", "c.md"].map((name) => new File(["x"], name));
    await user.upload(screen.getByLabelText("Upload files"), files);
    expect((await screen.findByRole("alert")).textContent).toContain("The file is empty.");
    expect(post).toHaveBeenCalledTimes(2);
    const sent = post.mock.calls[0]?.[1].bodySerializer() as FormData;
    expect((sent.get("file") as File).name).toBe("a.md");
  });

  test("cannot be submitted while a file is on its way, or it would be missing", async () => {
    const user = userEvent.setup();
    const { promise, resolve: arrive } = Promise.withResolvers<unknown>();
    post.mockReturnValue(promise);
    renderPage(<ProjectForm project={PROJECT} />);
    await user.click(screen.getByLabelText("Everyone in our team agrees to this."));
    const submit = screen.getByRole("button", { name: "Submit the project" });
    expect(submit).toHaveProperty("disabled", false);
    await user.upload(screen.getByLabelText("Upload files"), new File(["# Us"], "report.md"));
    expect(submit).toHaveProperty("disabled", true);
    arrive(answer({ id: "f-1" }, 201));
    await waitFor(() => expect(submit).toHaveProperty("disabled", false));
  });
});
