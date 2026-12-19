import { readFileSync } from "node:fs";

import { expect } from "@playwright/test";

import { confirm, inspect, signIn, test } from "./people";
import {
  assignJudge,
  createHackathon,
  EVALUATED,
  evaluate,
  submitProject,
  writeRubric,
} from "./story";

const TITLE = "Campus Hack";

test("from a new hackathon to the released results", async ({ browser }) => {
  const organizer = await signIn(browser, "organizer");
  await createHackathon(organizer, TITLE);
  await writeRubric(organizer);

  const asha = await signIn(browser, "asha");
  await submitProject(asha, TITLE, "Alpha", "Queue Helper D=5.00");
  const ben = await signIn(browser, "ben");
  await submitProject(ben, TITLE, "Beta", "Night Bus D=5.01");

  await evaluate(organizer);

  // Exactly 5.00 is within the rule, 5.01 is not (BR-04).
  const alpha = organizer.getByRole("row", { name: /Alpha/ });
  const beta = organizer.getByRole("row", { name: /Beta/ });
  await expect(alpha).toContainText("Scored by the rule", EVALUATED);
  await expect(alpha).toContainText("82.5");
  await expect(beta).toContainText("Waiting for a judge", EVALUATED);

  // Before the release, the state tells a team nothing.
  await asha.reload();
  await expect(asha.getByText("Being evaluated")).toBeVisible();
  await expect(asha.getByText("82.5")).toHaveCount(0);

  await confirm(organizer, "Draw the spot check");
  await expect(alpha).toContainText("A judge's spot check");
  await assignJudge(organizer, "Alpha");
  await assignJudge(organizer, "Beta");
  await inspect(organizer, "organizer-submissions");

  const judge = await signIn(browser, "judge");
  await inspect(judge, "judge-queue");
  await judge.getByRole("link", { name: "Night Bus D=5.01" }).click();
  await expect(judge).toHaveTitle("Comparison, Night Bus D=5.01 | Dual Lens");
  await expect(judge.getByRole("main")).toBeFocused();
  await expect(judge.getByText("5.01 marks apart.")).toBeVisible();
  await expect(judge.getByText("The two totals differ by more than 5 marks.")).toBeVisible();
  await judge.getByRole("button", { name: /^F1:/ }).first().click();
  await expect(judge.getByRole("dialog")).toContainText("The average wait fell from 25 to 14");
  await judge.getByRole("button", { name: "Close" }).click();
  await expect(judge.getByRole("button", { name: /^F1:/ }).first()).toBeFocused();
  await judge.getByText("Both views in short").click();
  await expect(judge.getByText("Written by an AI (scripted-brief)")).toBeVisible();
  await judge.getByLabel("Final score").fill("84.5");
  await judge.getByLabel("Reason for this score").fill("The measurements support a score between both.");
  await judge.getByLabel("Comment for the team (optional)").fill("Good measurements.");
  await judge.getByLabel("Notes for the organizer (optional)").fill("Secret note.");
  await inspect(judge, "judge-comparison");
  await confirm(judge, "Decide");
  await expect(judge.getByRole("region", { name: "Result" })).toContainText("84.5");
  // The form is gone, so the focus goes to what came in its place, and a screen reader hears it.
  await expect(judge.getByRole("heading", { name: "Result" })).toBeFocused();
  await expect(judge.getByText("Your decision is saved.")).toBeAttached();

  await judge.getByRole("link", { name: "Judge", exact: true }).click();
  await judge.getByRole("link", { name: "Queue Helper D=5.00" }).click();
  await judge.getByLabel("Yes, I agree with it").check();
  await judge.getByRole("button", { name: "Send my answer" }).click();
  await expect(judge.getByText("The judge agrees with this result.")).toBeVisible();

  await organizer.getByRole("link", { name: "Overview" }).click();
  await confirm(organizer, "Release what is ready");
  await expect(organizer.getByRole("main").getByText("2 results are released. 0 still wait")).toBeVisible();
  await inspect(organizer, "organizer-overview");
  await confirm(organizer, "Complete this hackathon");

  await organizer.getByRole("link", { name: "Report", exact: true }).click();
  await expect(organizer.getByRole("region", { name: "Results" })).toContainText("1 (50.0%)");
  await inspect(organizer, "organizer-report");
  const downloading = organizer.waitForEvent("download");
  await organizer.getByRole("button", { name: "Download as a table (CSV)" }).click();
  const table = readFileSync(await (await downloading).path(), "utf-8");
  expect(table.startsWith("\ufeffteam,project,state,score")).toBe(true);
  expect(table).toContain("Alpha,Queue Helper D=5.00,RELEASED,82.5,rule,80.00,85.00,5.00");
  expect(table).toContain("Beta,Night Bus D=5.01,RELEASED,84.5,judge,80.00,85.01,5.01");

  await ben.reload();
  await expect(ben.getByRole("region", { name: "Score" })).toContainText("84.5");
  await expect(ben.getByText("Good measurements.")).toBeVisible();
  await expect(ben.getByText("Secret note.")).toHaveCount(0);
  await expect(ben.getByText(/F1:/)).toHaveCount(0);
  await inspect(ben, "student-result");
  await asha.reload();
  await expect(asha.getByRole("region", { name: "Score" })).toContainText("82.5");

  for (const page of [organizer, asha, ben, judge]) await page.close();
});
