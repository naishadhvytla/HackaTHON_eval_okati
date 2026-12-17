import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { answer, refetch, refusal } from "../../../../../tests/person";

import { ProjectPage } from "./project";

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("@/api/client", () => ({ api: { GET: get, PUT: put } }));

const PROJECT = {
  id: "p-1",
  hackathon_id: "h-1",
  team_id: "t-1",
  state: "DRAFT",
  submitted_at: null,
  updated_at: "2026-12-17T10:00:00Z",
  title: "Queue Helper",
  abstract: "Old text.",
  alignment: null,
  technologies: null,
  github_url: null,
  demo_url: null,
  files: [],
};
const HACKATHON = {
  id: "h-1",
  title: "Campus Hack",
  state: "PUBLISHED",
  submission_deadline: "2099-01-01T00:00:00Z",
};
const BY_A_TEAMMATE = { ...PROJECT, abstract: "Ben's text.", updated_at: "2026-12-17T11:00:00Z" };

let client: QueryClient;
let project: () => unknown;
let hackathon: () => unknown;

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  project = () => answer(PROJECT);
  hackathon = () => answer(HACKATHON);
  get.mockImplementation(async (path: string) =>
    path.startsWith("/submissions") ? project() : hackathon(),
  );
});

const show = () =>
  render(
    <QueryClientProvider client={client}>
      <ProjectPage id="p-1" />
    </QueryClientProvider>,
  );
const refresh = () => refetch(client);
const abstract = () => screen.getByLabelText<HTMLTextAreaElement>("Abstract");

describe("writing a project", () => {
  test("nothing that was typed is lost when the connection breaks for a moment", async () => {
    const user = userEvent.setup();
    show();
    await user.type(await screen.findByLabelText("Abstract"), " And new.");
    project = hackathon = () => refusal("UNAVAILABLE", "Not available.", 503);
    await refresh();
    expect(abstract().value).toBe("Old text. And new.");
  });

  test("a form without changes follows the teammates", async () => {
    show();
    await screen.findByLabelText("Abstract");
    project = () => answer(BY_A_TEAMMATE);
    await refresh();
    expect(abstract().value).toBe("Ben's text.");
  });

  test.each([
    ["Keep my text", "Old text. Mine."],
    ["Show the new version", "Ben's text."],
  ])("if both have changed it, the person chooses: %s", async (choice, expected) => {
    const user = userEvent.setup();
    show();
    await user.type(await screen.findByLabelText("Abstract"), " Mine.");
    project = () => answer(BY_A_TEAMMATE);
    await refresh();
    expect(abstract().value).toBe("Old text. Mine.");
    await user.click(screen.getByRole("button", { name: choice }));
    expect(abstract().value).toBe(expected);
    expect(screen.queryByRole("button", { name: choice })).toBeNull();

    put.mockResolvedValue(answer({ ...BY_A_TEAMMATE, updated_at: "2026-12-17T12:00:00Z" }));
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
    expect(put.mock.calls[0]?.[1].body.based_on).toBe(BY_A_TEAMMATE.updated_at);
  });

  test("text typed while saving is not called saved", async () => {
    const user = userEvent.setup();
    const { promise, resolve } = Promise.withResolvers<unknown>();
    put.mockReturnValue(promise);
    show();
    await user.type(await screen.findByLabelText("Abstract"), " One.");
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    await user.type(abstract(), " Two.");
    const stored = { ...PROJECT, abstract: "Old text. One.", updated_at: "2026-12-17T12:00:00Z" };
    await act(async () => resolve(answer(stored)));
    expect(abstract().value).toBe("Old text. One. Two.");
    expect(screen.queryByText("Your draft is saved.")).toBeNull();
    expect(screen.queryByRole("button", { name: "Keep my text" })).toBeNull();
  });

  test("a draft never looks closed only because the hackathon did not load", async () => {
    hackathon = () => refusal("UNAVAILABLE", "Not available at the moment.", 503);
    show();
    expect((await screen.findByRole("alert")).textContent).toContain("Not available");
    expect(screen.queryByText("Old text.")).toBeNull();
  });

  test("after the deadline it says so instead of letting people write", async () => {
    hackathon = () => answer({ ...HACKATHON, submission_deadline: "2026-01-01T00:00:00Z" });
    show();
    expect(await screen.findByText(/was never submitted/)).toBeDefined();
    expect(screen.queryByLabelText("Abstract")).toBeNull();
  });
});
