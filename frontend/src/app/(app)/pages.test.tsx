import { screen, waitFor, within } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { change, requests, serve } from "../../../tests/fake-api";
import { refusal, renderPage } from "../../../tests/person";

import { AccountPage } from "./account/account";
import { AuditLog } from "./admin/log/audit-log";
import { People } from "./admin/people/people";
import { OneReport } from "./admin/reports/[id]/one-report";
import { ReportList } from "./admin/reports/report-list";
import { Settings } from "./admin/settings/settings";
import { HackathonPage } from "./hackathons/[id]/hackathon";
import { HackathonList } from "./hackathons/hackathon-list";
import HomePage from "./home/page";
import { Queue } from "./judge/queue";

const { router, me } = vi.hoisted(() => ({
  router: { replace: vi.fn(), push: vi.fn() },
  me: {
    id: "u-1",
    email: "ada@demo.test",
    display_name: "Ada",
    college: null as string | null,
    roles: ["STUDENT"],
  },
}));
vi.mock("@/api/client", async () => (await import("../../../tests/fake-api")).client);
vi.mock("@/auth/session", () => ({ useAccount: () => ({ data: me }) }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/" }));

beforeEach(() => {
  vi.clearAllMocks();
  me.roles = ["STUDENT"];
});

async function confirm(user: UserEvent, action: string, name = action) {
  await user.click(await screen.findByRole("button", { name }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: action }));
}

describe("the first page after signing in", () => {
  test.each([
    [["STUDENT"], "/hackathons"],
    [["STUDENT", "ORGANIZER"], "/organize"],
    [["STUDENT", "ORGANIZER", "JUDGE"], "/judge"],
    [["ADMINISTRATOR"], "/admin/people"],
  ])("for %s it is %s", (roles, page) => {
    me.roles = roles;
    renderPage(<HomePage />);
    expect(router.replace).toHaveBeenCalledWith(page);
  });
});

test("the own account can be changed", async () => {
  const user = userEvent.setup();
  serve({ "PUT /account": {} });
  renderPage(<AccountPage />);
  await user.type(screen.getByLabelText("Your college (optional)"), "Hilltop");
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Your changes are saved.")).toBeDefined();
  expect(requests("PUT /account")[0]?.body).toEqual({ display_name: "Ada", college: "Hilltop" });
});

describe("hackathons for students", () => {
  const HACKATHON = {
    id: "h-1",
    title: "Campus Hack",
    description: "With prizes.",
    problem_statement: "Shorter queues.",
    state: "PUBLISHED",
    submission_deadline: "2099-01-01T00:00:00Z",
    min_team_size: 2,
    max_team_size: 3,
    is_own: false,
  };
  const TEAM = {
    id: "t-1",
    hackathon_id: "h-1",
    submission_id: "s-1",
    name: "Alpha",
    join_code: "ABCDE23456",
    members: [{ id: "u-1", name: "Ada" }],
  };
  const PAGE = {
    "GET /hackathons/{hackathon_id}": HACKATHON,
    "GET /hackathons/{hackathon_id}/team": TEAM,
    "GET /hackathons/{hackathon_id}/rubrics": { rubrics: [] },
    "GET /submissions/{submission_id}": { id: "s-1", state: "DRAFT" },
  };

  test("a team is joined with its code", async () => {
    const user = userEvent.setup();
    serve({
      "GET /hackathons": { hackathons: [HACKATHON], has_more: false },
      "POST /teams/join": refusal("CONFLICT", "This code is not valid.", 409),
    });
    renderPage(<HackathonList />);
    expect((await screen.findByText(/^Submit by/)).textContent).toContain("days left");
    await user.type(screen.getByLabelText("Code of the team"), "abc");
    await user.click(screen.getByRole("button", { name: "Join this team" }));
    expect((await screen.findByRole("alert")).textContent).toContain("This code is not valid.");
    expect(router.push).not.toHaveBeenCalled();
    change({ "POST /teams/join": TEAM });
    await user.click(screen.getByRole("button", { name: "Join this team" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/hackathons/h-1"));
  });

  test("without a team one forms one, and then sees its code", async () => {
    const user = userEvent.setup();
    serve({
      ...PAGE,
      "GET /hackathons/{hackathon_id}/team": null,
      "POST /hackathons/{hackathon_id}/team": () => {
        change({ "GET /hackathons/{hackathon_id}/team": TEAM });
        return TEAM;
      },
    });
    renderPage(<HackathonPage id="h-1" />);
    await user.type(await screen.findByLabelText("Name of the team"), "Alpha");
    await user.click(screen.getByRole("button", { name: "Form this team" }));
    expect(await screen.findByText("ABCDE23456")).toBeDefined();
    expect(screen.getByText("This team needs at least 2 people to submit.")).toBeDefined();
    expect(screen.getByRole("link", { name: "Work on the project" })).toBeDefined();
  });

  test.each([
    ["the team is full", { "GET /hackathons/{hackathon_id}": { ...HACKATHON, max_team_size: 1 } }, true],
    ["it is submitted", { "GET /submissions/{submission_id}": { id: "s-1", state: "SUBMITTED" } }, false],
    [
      "the deadline has passed",
      { "GET /hackathons/{hackathon_id}": { ...HACKATHON, submission_deadline: "2020-01-01T00:00:00Z" } },
      false,
    ],
  ])("the code is no use when %s", async (_, answers, canLeave) => {
    serve({ ...PAGE, ...answers });
    renderPage(<HackathonPage id="h-1" />);
    await screen.findByRole("link", { name: /the project$/ });
    expect(screen.queryByText("ABCDE23456")).toBeNull();
    expect(screen.queryByRole("button", { name: "Leave the team" }) !== null).toBe(canLeave);
  });

  test("leaving the last time deletes the team, and the page says so", async () => {
    const user = userEvent.setup();
    serve({ ...PAGE, "DELETE /hackathons/{hackathon_id}/team/me": undefined });
    renderPage(<HackathonPage id="h-1" />);
    await user.click(await screen.findByRole("button", { name: "Leave the team" }));
    expect(screen.getByRole("dialog").textContent).toContain("so it is deleted");
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Leave the team" }),
    );
    expect(await screen.findByLabelText("Name of the team")).toBeDefined();
  });

  test("an organizer cannot take part in the own hackathon", async () => {
    serve({ ...PAGE, "GET /hackathons/{hackathon_id}": { ...HACKATHON, is_own: true } });
    renderPage(<HackathonPage id="h-1" />);
    expect(await screen.findByText(/so you cannot take part/)).toBeDefined();
    expect(requests("GET /hackathons/{hackathon_id}/team")).toHaveLength(0);
  });
});

test("the queue of a judge has open work first and done work apart", async () => {
  const review = {
    job_id: "j-1",
    title: "Queue Helper",
    hackathon: "Campus Hack",
    kind: "DECISION",
    assigned_at: "2026-12-17T10:00:00Z",
    is_done: false,
  };
  const checked = { ...review, job_id: "j-2", title: "Night Bus", kind: "SPOT_CHECK", is_done: true };
  serve({ "GET /reviews": { reviews: [review, checked] } });
  const { unmount } = renderPage(<Queue />);
  const link = await screen.findByRole("link", { name: "Queue Helper" });
  expect(link.getAttribute("href")).toBe("/reviews/j-1");
  expect(link.closest("details")).toBeNull();
  expect(screen.getByText("Night Bus").closest("details")).not.toBeNull();
  unmount();
  serve({ "GET /reviews": { reviews: [checked] } });
  renderPage(<Queue />);
  expect(await screen.findByText(/^Nothing waits for you/)).toBeDefined();
});

test("administrators find the report of every hackathon", async () => {
  const user = userEvent.setup();
  const hackathon = { id: "h-1", title: "Campus Hack", state: "EVALUATION" };
  serve({
    "GET /hackathons": { hackathons: [hackathon], has_more: true },
    "GET /hackathons/{hackathon_id}": hackathon,
    "GET /hackathons/{hackathon_id}/report": refusal("UNAVAILABLE", "Not now.", 503),
  });
  const { unmount } = renderPage(<ReportList />);
  const link = await screen.findByRole("link", { name: "Campus Hack" });
  expect(link.getAttribute("href")).toBe("/admin/reports/h-1");
  await user.click(screen.getByRole("button", { name: "Older" }));
  await waitFor(() => expect(requests("GET /hackathons")).toHaveLength(2));
  // Without it the list has only open hackathons, and a report matters most after that.
  expect(requests("GET /hackathons").map((one) => one.params?.query)).toEqual([
    { every: true, page: 1 },
    { every: true, page: 2 },
  ]);
  unmount();
  renderPage(<OneReport id="h-1" />);
  expect(await screen.findByRole("heading", { name: "Campus Hack" })).toBeDefined();
  expect((await screen.findByRole("alert")).textContent).toContain("Not now.");
});

describe("people", () => {
  const PERSON = { id: "u-7", email: "asha@demo.test", display_name: "Asha", college: "Hilltop", roles: ["STUDENT"] };
  const SEARCH = "POST /admin/users/search";

  beforeEach(() => serve({ [SEARCH]: { people: [PERSON], has_more: false } }));

  test("a role is given and taken away after a question", async () => {
    const user = userEvent.setup();
    const route = "/admin/users/{user_id}/roles/{role}";
    change({ [`PUT ${route}`]: {}, [`DELETE ${route}`]: {} });
    renderPage(<People />);
    await confirm(user, "Make judge", "Make judge for Asha");
    expect(await screen.findByText("Asha has this role now: Judge.")).toBeDefined();
    expect(requests(`PUT ${route}`)[0]?.params?.path).toEqual({ user_id: "u-7", role: "JUDGE" });
    await confirm(user, "Take away: Student", "Take away: Student for Asha");
    expect(await screen.findByText("Asha no longer has this role: Student.")).toBeDefined();
  });

  test.each([
    [true, "The account is deleted."],
    [false, /^The account is anonymous now/],
  ])("deleting an account says what really happened", async (isDeleted, text) => {
    const user = userEvent.setup();
    change({ "DELETE /admin/users/{user_id}": { is_deleted: isDeleted } });
    renderPage(<People />);
    await confirm(user, "Delete the account", "Delete the account of Asha");
    expect(await screen.findByText(text)).toBeDefined();
  });

  test("a refusal stays in the question, so that it is seen", async () => {
    const user = userEvent.setup();
    const message = "This is the last administrator.";
    change({ "DELETE /admin/users/{user_id}": refusal("CONFLICT", message, 409) });
    renderPage(<People />);
    await confirm(user, "Delete the account", "Delete the account of Asha");
    const dialog = screen.getByRole("dialog");
    expect((await within(dialog).findByRole("alert")).textContent).toContain(message);
  });

  // An address in a link would stay in the logs of every server on the way.
  test("searches with the text in the body", async () => {
    const user = userEvent.setup();
    renderPage(<People />);
    await screen.findByText("Asha");
    await user.type(screen.getByLabelText("Name or email address"), "asha@demo.test");
    await user.click(screen.getByRole("button", { name: "Search" }));
    await user.selectOptions(screen.getByLabelText("Role"), "Judge");
    await waitFor(() => expect(requests(SEARCH)).toHaveLength(3));
    expect(requests(SEARCH)[2]?.body).toEqual({ text: "asha@demo.test", role: "JUDGE", page: 1 });
  });
});

describe("settings", () => {
  const setting = (key: string, value: string, inEffect = value) => ({
    key,
    value,
    in_effect: inEffect,
    justification: null,
    changed_at: null,
  });

  test("says when scoring without a judge is switched on but has no effect", async () => {
    serve({
      "GET /admin/settings": { settings: [setting("auto_finalization_enabled", "true", "false")] },
      "GET /admin/benchmarks": { runs: [] },
    });
    renderPage(<Settings />);
    expect(await screen.findByText(/switched on but has no effect/)).toBeDefined();
  });

  test("a change needs a reason, and can be taken back before it is saved", async () => {
    const user = userEvent.setup();
    const route = "PUT /admin/settings/{key}";
    const fields = [{ field: "justification", message: "Please write at least 30 characters." }];
    serve({
      "GET /admin/settings": { settings: [setting("spot_check_share", "0.10")] },
      "GET /admin/benchmarks": { runs: [] },
      [route]: refusal("VALIDATION_FAILED", "Not valid.", 422, fields),
    });
    renderPage(<Settings />);
    const value = await screen.findByLabelText("Value");
    expect(screen.queryByLabelText("Reason for this change")).toBeNull();
    await user.clear(value);
    await user.type(value, "0.2");
    await user.click(screen.getByRole("button", { name: "Save this setting" }));
    expect(await screen.findByText("Please write at least 30 characters.")).toBeDefined();
    const reason = screen.getByLabelText("Reason for this change");
    await waitFor(() => expect(document.activeElement).toBe(reason));
    expect(requests(route)[0]).toMatchObject({
      params: { path: { key: "spot_check_share" } },
      body: { value: "0.2", justification: "" },
    });
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(value).toHaveProperty("value", "0.10");
  });
});

describe("the audit log", () => {
  const event = (sequence: number) => ({
    sequence,
    is_readable: true,
    action: "review.finalized",
    occurred_at: "2026-12-17T10:00:00Z",
    actor_id: null,
    actor_role: "SYSTEM",
    entity_type: "job",
    entity_id: "j-1",
    details: { score: "84.5" },
  });
  const CHECK = "POST /admin/audit/check";

  test("shows a destroyed entry as such, and older ones on demand", async () => {
    const user = userEvent.setup();
    serve({
      "GET /admin/audit": ({ params }: { params: { query: { before: number | null } } }) =>
        params.query.before === null
          ? { events: [event(9), { sequence: 8, is_readable: false }], next_before: 8 }
          : { events: [event(7)], next_before: null },
    });
    renderPage(<AuditLog />);
    expect(await screen.findByText(/Entry 8 was destroyed/)).toBeDefined();
    await user.click(screen.getByRole("button", { name: "Show older entries" }));
    expect(await screen.findByText("7")).toBeDefined();
    expect(screen.queryByRole("button", { name: "Show older entries" })).toBeNull();
    await user.type(screen.getByLabelText("Action"), " review.finalized ");
    await user.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() => expect(requests("GET /admin/audit")).toHaveLength(3));
    expect(requests("GET /admin/audit")[2]?.params?.query).toMatchObject({
      action: "review.finalized",
      entity_id: null,
    });
  });

  test("a changed log is an alarm with every sign of it", async () => {
    const user = userEvent.setup();
    serve({
      "GET /admin/audit": { events: [], next_before: null },
      [CHECK]: {
        is_intact: false,
        checked: 5,
        first_bad_sequence: 3,
        matches_anchor: false,
        jobs_without_event: 2,
        anchor: null,
      },
    });
    renderPage(<AuditLog />);
    await user.type(screen.getByLabelText("Anchor of an earlier check (optional)"), "5:abc");
    await user.click(screen.getByRole("button", { name: "Check the log" }));
    const alarm = await screen.findByRole("alert");
    expect(alarm.textContent).toContain("Entry 3 is the first that does not fit.");
    expect(alarm.textContent).toContain("It does not match the earlier anchor.");
    expect(alarm.textContent).toContain("2 finished evaluations have no entry.");
    expect(requests(CHECK)[0]?.body).toEqual({ anchor: "5:abc" });
  });
});
