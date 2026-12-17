import { expect } from "@playwright/test";

import { confirm, inspect, signIn, test } from "./people";

test("roles, settings and the audit log", async ({ browser }) => {
  const admin = await signIn(browser, "admin");
  await admin.getByRole("link", { name: "People" }).click();
  await admin.getByLabel("Name or email address").fill("asha");
  await admin.getByRole("button", { name: "Search" }).click();
  const asha = admin.getByRole("listitem").filter({ hasText: "Asha Rao" });
  await expect(asha).toBeVisible();
  await expect(admin.getByText("Ben Li")).toHaveCount(0);
  await confirm(admin, "Make judge", "for Asha Rao");
  await expect(asha.getByRole("button", { name: "Take away: Judge for Asha Rao" })).toBeVisible();
  await inspect(admin, "administrator-people");
  await confirm(admin, "Take away: Judge", "for Asha Rao");
  await expect(asha.getByRole("button", { name: "Make judge for Asha Rao" })).toBeVisible();

  await admin.getByRole("link", { name: "Settings" }).click();
  // The demo has an approved exception, because a script has no quality to measure.
  await expect(admin.getByText("Exception approved")).toBeVisible();
  const share = admin.getByRole("region", { name: "Size of the spot check" });
  await share.getByLabel("Value").fill("7");
  await share.getByLabel("Reason for this change").fill("We want to check many more of the results.");
  await share.getByRole("button", { name: "Save this setting" }).click();
  await expect(share.getByLabel("Value")).toHaveAttribute("aria-invalid", "true");
  await share.getByLabel("Value").fill("0.5");
  await share.getByRole("button", { name: "Save this setting" }).click();
  await expect(share.getByText("We want to check many more of the results.")).toBeVisible();
  await inspect(admin, "administrator-settings");

  await admin.getByRole("link", { name: "Audit log" }).click();
  await admin.getByRole("button", { name: "Check the log" }).click();
  const good = admin.getByRole("main").getByText(/All \d+ entries are as they were written/);
  await expect(good).toBeVisible();
  await inspect(admin, "administrator-log");
  const anchor = await admin.getByText(/^\d+:[0-9a-f]{64}$/).innerText();
  await admin.getByLabel("Anchor of an earlier check (optional)").fill(anchor.replace(/.$/, "x"));
  await admin.getByRole("button", { name: "Check the log" }).click();
  await expect(admin.getByText("An anchor looks like")).toBeVisible();
  await admin.getByLabel("Anchor of an earlier check (optional)").fill(anchor);
  await admin.getByRole("button", { name: "Check the log" }).click();
  await expect(good).toBeVisible();
  await admin.close();
});

test("pages of another role stay closed", async ({ browser }) => {
  const student = await signIn(browser, "asha");
  for (const path of ["/organize", "/judge", "/admin/people", "/admin/settings", "/admin/log", "/admin/reports"]) {
    await student.goto(path);
    await expect(student.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(student.getByText("This page is not for your account")).toBeVisible();
  }
  await student.close();
});
