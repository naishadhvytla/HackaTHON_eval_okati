import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import { inspect } from "./people";

test.describe("pages that need no account", () => {
  for (const [path, name] of [
    ["/", "start"],
    ["/sign-in", "sign-in"],
    ["/register", "register"],
    ["/forgot-password", "forgot-password"],
    ["/nowhere", "not-found"],
  ] as const) {
    test(name, async ({ page }) => {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await inspect(page, name);
    });
  }
});

test("works with the keyboard alone", async ({ page }) => {
  await page.goto("/sign-in");
  await expect(page.getByLabel("Email address")).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: /Skip/ })).toBeFocused();
  await page.getByLabel("Email address").focus();
  await page.keyboard.type("organizer@demo.test");
  await page.keyboard.press("Tab");
  await page.keyboard.type("demo-password");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();

  await page.goto("/organize/new");
  await page.getByLabel("Title").fill("Keyboard Hack");
  await page.getByLabel("The task").fill("Use no mouse.");
  await page.getByLabel("Start").fill("2026-01-01T09:00");
  await page.getByLabel("Deadline").fill("2099-01-01T18:00");
  await page.getByLabel("Title").press("Enter");
  const publish = page.getByRole("button", { name: "Publish" });
  await publish.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  // The focus stays inside the question, and goes back to where it was.
  for (let press = 0; press < 6; press += 1) {
    await page.keyboard.press("Tab");
    const isOutside = await page.evaluate(
      () => document.activeElement?.closest("dialog, body > :not(main)") === null &&
        document.activeElement !== document.body,
    );
    expect(isOutside).toBe(false);
  }
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(publish).toBeFocused();
});

/** What must never be in a file that the browser gets (TC-27, SEC-05). */
const SECRETS = [
  /sb_secret_[\w-]{8,}/,
  /\bsk-[\w-]{16,}/,
  /\beyJ[\w-]{10,}\.eyJ[\w-]{10,}/,
  /-----BEGIN [A-Z ]*PRIVATE KEY/,
  /postgres(ql)?(\+\w+)?:\/\/[^\s"']*:[^\s"']*@/,
  /service_role/,
];

function secretsIn(text: string, names: readonly string[]): string[] {
  const patterns = SECRETS.filter((pattern) => pattern.test(text)).map(String);
  return [...patterns, ...names.filter((name) => new RegExp(`\\b${name}\\b`).test(text))];
}

test("TC-27: the website that was built has no secret in it", () => {
  const example = readFileSync("../.env.example", "utf-8");
  // Not a value, but even the name of a server setting would mean that server code got here.
  const names = [...example.matchAll(/^#?\s*([A-Z][A-Z0-9_]+)=/gm)]
    .map(([, name]) => name!)
    .filter((name) => !name.startsWith("NEXT_PUBLIC_"));
  expect(names.length).toBeGreaterThan(8);
  expect(secretsIn(`key = "sb_secret_${"a".repeat(20)}"`, names)).toHaveLength(1);
  expect(secretsIn(`process.env.${names[0]}`, names)).toEqual([names[0]]);

  const files = readdirSync(".next/static", { recursive: true, encoding: "utf-8" })
    .filter((name) => /\.(js|css|json|map|html|txt)$/.test(name));
  expect(files.length).toBeGreaterThan(10);
  expect(files.filter((name) => name.endsWith(".map"))).toEqual([]);
  const found = files.flatMap((name) =>
    secretsIn(readFileSync(join(".next/static", name), "utf-8"), names).map((hit) => `${name}: ${hit}`),
  );
  expect(found).toEqual([]);
});
