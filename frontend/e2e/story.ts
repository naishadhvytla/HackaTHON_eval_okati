/** The steps that several tests need. */
import { expect, type Page } from "@playwright/test";

import { confirm, inspect } from "./people";

export async function createHackathon(organizer: Page, hackathon: string): Promise<void> {
  await organizer.getByRole("link", { name: "New hackathon" }).click();
  await organizer.getByLabel("Title").fill(hackathon);
  await organizer.getByLabel("The task").fill("Make the queues on our campus shorter.");
  await organizer.getByLabel("Start").fill("2026-01-01T09:00");
  await organizer.getByLabel("Deadline").fill("2099-01-01T18:00");
  await organizer.getByLabel("Largest team").fill("2");
  await organizer.getByRole("button", { name: "Create the draft" }).click();
  await expect(organizer.getByRole("heading", { name: "What to do next" })).toBeVisible();
  await confirm(organizer, "Publish");
}

export async function writeRubric(organizer: Page): Promise<void> {
  await organizer.getByRole("link", { name: "Go to the rubric" }).click();
  for (const [index, [name, marks]] of [
    ["Problem understanding", "30"],
    ["Solution", "45.5"],
    ["Impact", "24.5"],
  ].entries()) {
    await organizer.getByRole("button", { name: "Add a criterion" }).click();
    await organizer.getByRole("textbox", { name: "Criterion", exact: true }).nth(index).fill(name!);
    await organizer.getByRole("textbox", { name: "Marks" }).nth(index).fill(marks!);
  }
  await expect(organizer.getByText("Total: 100")).toBeVisible();
  await expect(organizer.getByRole("button", { name: "Approve this version" })).toBeDisabled();
  await organizer.getByRole("button", { name: "Save the draft" }).click();
  await expect(organizer.getByRole("button", { name: "Approve this version" })).toBeEnabled();
  await inspect(organizer, "organizer-rubric");
  await confirm(organizer, "Approve this version");
  await expect(organizer.getByText("Approved on")).toBeVisible();
}

export async function submitProject(
  student: Page,
  hackathon: string,
  team: string,
  title: string,
): Promise<void> {
  await student.getByRole("link", { name: hackathon }).click();
  await student.getByLabel("Name of the team").fill(team);
  await student.getByRole("button", { name: "Form this team" }).click();
  await student.getByRole("link", { name: "Work on the project" }).click();
  await student.getByLabel("Title").fill(title);
  await student.getByLabel("Abstract").fill("It predicts how long people wait.");
  await student.getByLabel("How it answers the task").fill("People come when it is quiet.");
  await student.getByLabel("Technologies").fill("Python");
  await student.getByLabel("Upload files").setInputFiles({
    name: "report.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(`# ${title}\n\nThe average wait fell from 25 to 14 minutes in two weeks.`),
  });
  await expect(student.getByRole("button", { name: "Download report.md" })).toBeVisible();
  await student.getByLabel("Everyone in our team agrees to this.").check();
  await inspect(student, "student-project");
  await confirm(student, "Submit the project");
  await expect(student.getByText(/Submitted on/)).toBeVisible();
}

/**
 * How long a page may wait for the worker to finish an evaluation. It works in the background, and
 * on a busy computer building the evidence alone can take twenty seconds.
 */
export const EVALUATED = { timeout: 90_000 };

export async function evaluate(organizer: Page): Promise<void> {
  await organizer.getByRole("link", { name: "Overview" }).click();
  await confirm(organizer, "Close the submissions");
  await confirm(organizer, "Start the evaluation");
  await organizer.getByRole("link", { name: "Submissions", exact: true }).click();
}

export async function assignJudge(organizer: Page, team: string): Promise<void> {
  const row = organizer.getByRole("row", { name: new RegExp(team) });
  await row.getByRole("button", { name: /Assign a judge/ }).click();
  const dialog = organizer.getByRole("dialog");
  await dialog.getByLabel("Judge").selectOption({ label: "Jo Judge" });
  await dialog.getByRole("button", { name: "Assign this judge" }).click();
  await expect(row).toContainText("Jo Judge");
  await expect(dialog).toBeHidden();
}
