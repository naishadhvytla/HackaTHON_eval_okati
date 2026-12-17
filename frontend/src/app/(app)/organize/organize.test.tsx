import { screen, waitFor, within } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { change, requests, serve } from "../../../../tests/fake-api";
import { refusal, renderPage } from "../../../../tests/person";

import { HackathonFrame } from "./[id]/frame";
import { Overview } from "./[id]/overview";
import { RubricPage } from "./[id]/rubric/rubric";
import { Submissions } from "./[id]/submissions/submissions";
import { NewHackathon } from "./new/new-hackathon";
import { OwnHackathons } from "./own-hackathons";

const { router, at } = vi.hoisted(() => ({
  router: { replace: vi.fn(), push: vi.fn() },
  at: { path: "/organize/h-1" },
}));
vi.mock("@/api/client", async () => (await import("../../../../tests/fake-api")).client);
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => at.path }));

const HACKATHON = {
  id: "h-1",
  title: "Campus Hack",
  description: "",
  problem_statement: "Shorter queues.",
  state: "EVALUATION",
  starts_at: "2026-01-01T09:00:30Z",
  submission_deadline: "2026-02-01T18:00:15Z",
  min_team_size: 1,
  max_team_size: 4,
  budget_cap: null,
  is_own: true,
};
const ROW = {
  id: "s-1",
  team: "Alpha",
  title: "Queue Helper",
  files: 1,
  state: "PENDING_HUMAN_REVIEW",
  submitted_at: "2026-01-20T10:00:00Z",
  score: null,
  judge: null,
  waiting_for: "JUDGE",
  job: { id: "j-1", state: "SENT_FOR_REVIEW", issues: [], postponements: 0 },
};
const RUBRIC = {
  id: "r-1",
  version: "1",
  state: "APPROVED",
  criteria: [
    {
      criterion_id: "C1",
      name: "Idea",
      description: "New?",
      max_marks: "100",
      bands: [{ label: "Strong", description: "Nobody else has it." }],
    },
  ],
  total: "100",
  fingerprint: "f".repeat(64),
  approved_at: "2026-01-02T10:00:00Z",
};
const list = (...rows: object[]) => ({
  submissions: rows,
  has_more: false,
  counts: Object.fromEntries(
    rows.map((row) => [
      (row as typeof ROW).state,
      rows.filter((one) => (one as typeof ROW).state === (row as typeof ROW).state).length,
    ]),
  ),
});
const LIST = "GET /hackathons/{hackathon_id}/submissions";

beforeEach(() => {
  vi.clearAllMocks();
  at.path = "/organize/h-1";
  serve({
    "GET /hackathons/{hackathon_id}": HACKATHON,
    "GET /hackathons/{hackathon_id}/rubrics": { rubrics: [RUBRIC] },
    [LIST]: list(ROW),
  });
});

async function confirm(user: UserEvent, action: string) {
  await user.click(await screen.findByRole("button", { name: action }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: action }));
}

describe("the overview", () => {
  test.each([
    ["DRAFT", {}, "Publish", "publish"],
    ["PUBLISHED", {}, "Close the submissions", "close"],
    ["EVALUATION", { RELEASED: 1 }, "Complete this hackathon", "complete"],
  ])("moves a hackathon on from %s, after a second press", async (state, counts, action, step) => {
    const user = userEvent.setup();
    const route = `POST /hackathons/{hackathon_id}/${step}`;
    change({
      "GET /hackathons/{hackathon_id}": { ...HACKATHON, state },
      [LIST]: { submissions: [], has_more: false, counts },
      [route]: {},
    });
    renderPage(<Overview id="h-1" />);
    await user.click(await screen.findByRole("button", { name: action }));
    expect(requests(route)).toHaveLength(0);
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: action }));
    await waitFor(() => expect(requests(route)).toHaveLength(1));
  });

  test("if starting stops halfway, it says why and shows what has happened", async () => {
    const user = userEvent.setup();
    let request = 0;
    change({
      [LIST]: list({ ...ROW, state: "SUBMITTED" }),
      "POST /hackathons/{hackathon_id}/evaluations": () => {
        request += 1;
        if (request > 1) return refusal("TOO_MANY_REQUESTS", "Wait a minute.", 429);
        change({ [LIST]: list({ ...ROW, state: "UNDER_EVALUATION" }, { ...ROW, state: "SUBMITTED" }) });
        return { started: 200, remaining: 1 };
      },
    });
    renderPage(<Overview id="h-1" />);
    await confirm(user, "Start the evaluation");
    expect((await screen.findByRole("alert")).textContent).toContain("Wait a minute.");
    const counts = screen.getByRole("region", { name: "Projects" });
    await waitFor(() => expect(counts.textContent).toContain("Being evaluated1"));
  });

  test("releases and says how many still wait", async () => {
    const user = userEvent.setup();
    let request = 0;
    change({
      "POST /hackathons/{hackathon_id}/release": () => {
        request += 1;
        return request === 1 ? { released: 3, waiting: 2 } : { released: 0, waiting: 2 };
      },
    });
    renderPage(<Overview id="h-1" />);
    await confirm(user, "Release what is ready");
    expect(
      await screen.findByText("3 results are released. 2 still wait for something."),
    ).toBeDefined();
  });

  test("while evaluators work, the page refreshes itself until somebody stops it", async () => {
    const user = userEvent.setup();
    change({ [LIST]: list({ ...ROW, state: "UNDER_EVALUATION", waiting_for: "EVALUATION" }) });
    renderPage(<Overview id="h-1" />);
    await user.click(await screen.findByRole("button", { name: "Stop refreshing this page" }));
    expect(screen.getByRole("button", { name: "Go on refreshing this page" })).toBeDefined();
  });

  test("changes the budget without touching the seconds of the dates", async () => {
    const user = userEvent.setup();
    change({ "PUT /hackathons/{hackathon_id}": { ...HACKATHON, budget_cap: "25" } });
    renderPage(<Overview id="h-1" />);
    expect(await screen.findByLabelText("Title")).toHaveProperty("disabled", true);
    await user.type(screen.getByLabelText(/^Budget/), "25");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved.")).toBeDefined();
    expect(requests("PUT /hackathons/{hackathon_id}")[0]?.body).toMatchObject({
      budget_cap: "25",
      starts_at: HACKATHON.starts_at,
      submission_deadline: HACKATHON.submission_deadline,
    });
    await user.type(screen.getByLabelText(/^Budget/), "0");
    expect(screen.queryByText("Saved.")).toBeNull();
  });
});

describe("the list of submissions", () => {
  test("assigns a judge, but nobody who takes part", async () => {
    const user = userEvent.setup();
    change({
      "GET /hackathons/{hackathon_id}/judges": {
        judges: [
          { id: "u-1", name: "Jo", takes_part: false },
          { id: "u-2", name: "Asha", takes_part: true },
        ],
      },
      "PUT /submissions/{submission_id}/judge": {},
    });
    renderPage(<Submissions hackathonId="h-1" />);
    await user.click(await screen.findByRole("button", { name: "Assign a judge for Alpha" }));
    const dialog = screen.getByRole("dialog");
    const taking = await within(dialog).findByRole("option", { name: "Asha (takes part)" });
    expect(taking).toHaveProperty("disabled", true);
    await user.selectOptions(within(dialog).getByLabelText("Judge"), "Jo");
    await user.click(within(dialog).getByRole("button", { name: "Assign this judge" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(requests("PUT /submissions/{submission_id}/judge")[0]).toMatchObject({
      params: { path: { submission_id: "s-1" } },
      body: { judge_id: "u-1" },
    });
  });

  test.each([
    ["an evaluated project", ROW, "/reviews/j-1"],
    ["a project without an evaluation", { ...ROW, job: null, state: "SUBMITTED" }, "/projects/s-1"],
    [
      "a project whose evaluation has not begun",
      { ...ROW, job: { ...ROW.job, state: "PENDING" }, state: "UNDER_EVALUATION" },
      "/projects/s-1",
    ],
  ])("%s leads to the right page", async (_, row, href) => {
    change({ [LIST]: list(row) });
    renderPage(<Submissions hackathonId="h-1" />);
    const link = await screen.findByRole("link", { name: "Queue Helper" });
    expect(link.getAttribute("href")).toBe(href);
  });

  test("says what each result waits for, and what is ready", async () => {
    change({
      [LIST]: list(
        { ...ROW, id: "1", team: "Alpha", state: "AUTO_FINALIZED", waiting_for: null, score: "82.5" },
        { ...ROW, id: "2", team: "Beta", state: "RELEASED", waiting_for: null, score: "70" },
        { ...ROW, id: "3", team: "Gamma", state: "FINALIZED", waiting_for: "CORRECTION" },
      ),
    });
    renderPage(<Submissions hackathonId="h-1" />);
    const row = (team: string) => screen.getByRole("row", { name: new RegExp(team) }).textContent;
    await screen.findByText("Alpha");
    expect(row("Alpha")).toContain("82.5Ready to release");
    expect(row("Beta")).not.toContain("Ready to release");
    expect(row("Gamma")).toContain("Your answer to the judge");
  });

  test("offers the draw of the spot check only when it is due", async () => {
    const user = userEvent.setup();
    change({
      [LIST]: list({ ...ROW, state: "AUTO_FINALIZED", waiting_for: "SPOT_CHECK_DRAW" }),
      "POST /hackathons/{hackathon_id}/spot-check": () => {
        change({ [LIST]: list({ ...ROW, state: "AUTO_FINALIZED", waiting_for: "SPOT_CHECK" }) });
        return { drawn: 1 };
      },
    });
    renderPage(<Submissions hackathonId="h-1" />);
    await confirm(user, "Draw the spot check");
    expect(await screen.findByText("A judge's spot check")).toBeDefined();
    expect(screen.queryByRole("button", { name: "Draw the spot check" })).toBeNull();
  });

  test("filters by state and turns the pages", async () => {
    const user = userEvent.setup();
    change({ [LIST]: { ...list(ROW), has_more: true } });
    renderPage(<Submissions hackathonId="h-1" />);
    await user.click(await screen.findByRole("button", { name: "Next" }));
    await user.selectOptions(screen.getByLabelText("Show"), "Waiting for a judge (1)");
    await waitFor(() => expect(requests(LIST)).toHaveLength(3));
    expect(requests(LIST).map((request) => request.params?.query)).toEqual([
      { page: 1 },
      { page: 2 },
      { state: "PENDING_HUMAN_REVIEW", page: 1 },
    ]);
  });
});

describe("the rubric", () => {
  const draft = { ...RUBRIC, id: "r-2", version: "2", state: "DRAFT", approved_at: null };

  test("is fixed as soon as the evaluation has started", async () => {
    renderPage(<RubricPage hackathonId="h-1" />);
    expect(await screen.findByText(/the rubric is fixed/)).toBeDefined();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByRole("region", { name: "Version 1" }).textContent).toContain("Strong:");
  });

  test("a new version starts as a copy, and the approved one stays in sight", async () => {
    const user = userEvent.setup();
    change({ "GET /hackathons/{hackathon_id}": { ...HACKATHON, state: "PUBLISHED" } });
    renderPage(<RubricPage hackathonId="h-1" />);
    await user.click(await screen.findByRole("button", { name: "Write a new version" }));
    expect(screen.getByLabelText("Criterion")).toHaveProperty("value", "Idea");
    expect(screen.getByRole("button", { name: "Approve this version" })).toHaveProperty(
      "disabled",
      true,
    );
    expect(screen.getByRole("region", { name: "Version 1" })).toBeDefined();
  });

  test("edits the levels of a criterion", async () => {
    const user = userEvent.setup();
    const route = "PUT /hackathons/{hackathon_id}/rubrics/draft";
    change({
      "GET /hackathons/{hackathon_id}": { ...HACKATHON, state: "PUBLISHED" },
      "GET /hackathons/{hackathon_id}/rubrics": { rubrics: [draft] },
      [route]: draft,
    });
    renderPage(<RubricPage hackathonId="h-1" />);
    await user.click(await screen.findByRole("button", { name: "Add a level" }));
    await user.type(screen.getAllByLabelText("Level")[1]!, "Weak");
    await user.click(screen.getByRole("button", { name: "Remove level Strong" }));
    await user.click(screen.getByRole("button", { name: "Save the draft" }));
    expect(await screen.findByText("The draft is saved.")).toBeDefined();
    expect(requests(route)[0]?.body).toMatchObject({
      criteria: [{ criterion_id: "C1", bands: [{ label: "Weak", description: "" }] }],
    });
  });
});

describe("hackathons of an organizer", () => {
  test("the frame names the page and belongs to the organizer only", async () => {
    at.path = "/organize/h-1/rubric";
    const { unmount } = renderPage(<HackathonFrame id="h-1">content</HackathonFrame>);
    await screen.findByText("content");
    expect(document.title).toBe("Rubric, Campus Hack | Dual Lens");
    expect(screen.getByRole("link", { name: "Rubric" }).getAttribute("aria-current")).toBe("page");
    unmount();
    change({ "GET /hackathons/{hackathon_id}": { ...HACKATHON, is_own: false } });
    renderPage(<HackathonFrame id="h-1">content</HackathonFrame>);
    expect(await screen.findByText("Somebody else organizes this hackathon.")).toBeDefined();
    expect(screen.queryByText("content")).toBeNull();
  });

  test("a new one opens after it is made", async () => {
    const user = userEvent.setup();
    serve({ "POST /hackathons": { ...HACKATHON, id: "h-9", state: "DRAFT" } });
    renderPage(<NewHackathon />);
    await user.type(screen.getByLabelText("Title"), "Night Hack");
    await user.click(screen.getByRole("button", { name: "Create the draft" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/organize/h-9"));
    expect(requests("POST /hackathons")[0]?.body).toMatchObject({
      title: "Night Hack",
      starts_at: null,
      submission_deadline: null,
      budget_cap: null,
      min_team_size: 1,
      max_team_size: 4,
    });
  });

  test("the list shows only the own ones, page by page", async () => {
    const user = userEvent.setup();
    const without = { ...HACKATHON, id: "h-2", title: "Later", submission_deadline: null };
    serve({ "GET /hackathons": { hackathons: [HACKATHON, without], has_more: true } });
    renderPage(<OwnHackathons />);
    expect((await screen.findByText("Later")).getAttribute("href")).toBe("/organize/h-2");
    expect(screen.getByText("No deadline yet")).toBeDefined();
    await user.click(screen.getByRole("button", { name: "Older" }));
    await waitFor(() => expect(requests("GET /hackathons")).toHaveLength(2));
    expect(requests("GET /hackathons")[1]?.params?.query).toEqual({ owned: true, page: 2 });
  });
});
