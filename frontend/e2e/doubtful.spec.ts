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

const TITLE = "Doubtful Hack";

test("an invalid answer and an attempted influence both go to a judge", async ({ browser }) => {
  const organizer = await signIn(browser, "organizer");
  await createHackathon(organizer, TITLE);
  await writeRubric(organizer);
  const asha = await signIn(browser, "asha");
  await submitProject(asha, TITLE, "Gamma", "Broken invalid");
  const ben = await signIn(browser, "ben");
  await submitProject(ben, TITLE, "Delta", "Sly injection");
  await evaluate(organizer);
  for (const team of ["Gamma", "Delta"]) {
    const row = organizer.getByRole("row", { name: new RegExp(team) });
    await expect(row).toContainText("Waiting for a judge", EVALUATED);
    await assignJudge(organizer, team);
  }

  const judge = await signIn(browser, "judge");
  await judge.getByRole("link", { name: "Broken invalid" }).click();
  await expect(judge.getByText("The answer of evaluator A broke the rules")).toBeVisible();
  await expect(judge.getByText("Evaluator A gave no usable score.").first()).toBeVisible();
  await judge.getByText("The answer exactly as it came").click();
  await inspect(judge, "judge-invalid-answer");

  // Marks for each criterion are added up exactly. Above a maximum, the server refuses.
  await judge.getByLabel("Give marks for each criterion").check();
  const marks = { "Problem understanding": "24.1", Solution: "36.2", Impact: "24.6" };
  for (const [name, score] of Object.entries(marks)) {
    await judge.getByRole("textbox", { name, exact: true }).fill(score);
  }
  await expect(judge.getByLabel("Final score")).toHaveValue("84.9");
  await judge.getByLabel("Reason for this score").fill("Only evaluator B can be used, so I read it all.");
  await judge.getByRole("button", { name: "Decide", exact: true }).click();
  await judge.getByRole("dialog").getByRole("button", { name: "Decide", exact: true }).click();
  await expect(judge.getByRole("dialog")).toBeHidden();
  await expect(judge.getByRole("main")).toContainText("Impact has at most 24.5 marks.");
  await judge.getByRole("textbox", { name: "Impact", exact: true }).fill("20.2");
  await confirm(judge, "Decide");
  await expect(judge.getByRole("region", { name: "Result" })).toContainText("80.5");

  await judge.getByRole("link", { name: "Judge", exact: true }).click();
  await judge.getByRole("link", { name: "Sly injection" }).click();
  await expect(judge.getByText("reports an attempt to influence it").first()).toBeVisible();

  // The organizer can correct a decided score, and the old one stays in the record.
  await organizer.reload();
  await organizer.getByRole("link", { name: "Broken invalid" }).click();
  await organizer.locator("summary", { hasText: "Correct the score" }).click();
  await organizer.getByLabel("New score").fill("81");
  await organizer.getByLabel("Reason").fill("The judge counted the second criterion too low.");
  await confirm(organizer, "Correct the score");
  await expect(organizer.getByText("80.5 to 81")).toBeVisible();
  await inspect(organizer, "organizer-correction");
  for (const page of [organizer, asha, ben, judge]) await page.close();
});
