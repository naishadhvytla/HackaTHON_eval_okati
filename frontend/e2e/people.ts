import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type Browser, type Page } from "@playwright/test";

const PASSWORD = "demo-password"; // of the accounts in backend/e2e/stack.py, which exist only there

export type Name = "admin" | "organizer" | "judge" | "asha" | "ben";

/** Errors in the browser, and whatever the content security policy has blocked. */
const problems: string[] = [];

function watch(page: Page, name: string): void {
  page.on("pageerror", (error) => problems.push(`${name}: ${error.message}`));
  page.on("console", (message) => {
    if (message.text().includes("Content Security Policy")) {
      problems.push(`${name}: ${message.text()}`);
    }
  });
}

/** Every test fails if a page had an error, also one that nobody would see. */
export const test = base.extend<{ noProblems: void }>({
  noProblems: [
    async ({ page }, use) => {
      problems.length = 0;
      watch(page, "page");
      await use();
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

/** A browser window of its own, signed in as this person. */
export async function signIn(browser: Browser, name: Name): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  watch(page, name);
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(`${name}@demo.test`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await expect(page).not.toHaveURL(/sign-in|home/);
  return page;
}

/** Presses a button that asks first, and confirms. */
export async function confirm(page: Page, action: string, about?: string): Promise<void> {
  const name = about === undefined ? action : `${action} ${about}`;
  await page.getByRole("button", { name, exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: action, exact: true }).click();
  await expect(dialog).toBeHidden();
}

/**
 * Looks at a page as it is now: the rules of WCAG 2.2 AA, its width on a phone, and a picture of both.
 */
export async function inspect(page: Page, name: string): Promise<void> {
  await expect(page.locator("[aria-busy=true]")).toHaveCount(0);
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
    .analyze();
  const found = violations.map(({ id, nodes }) => `${id}: ${nodes.map((node) => node.html)}`);
  expect.soft(found, `accessibility of ${name}`).toEqual([]);
  await page.screenshot({ path: `e2e/screenshots/${name}.png`, fullPage: true });

  const usual = page.viewportSize()!;
  await page.setViewportSize({ width: 360, height: 740 });
  const tooWide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  expect.soft(tooWide, `${name} is wider than a phone`).toBeLessThanOrEqual(0);
  await page.screenshot({ path: `e2e/screenshots/${name}-phone.png`, fullPage: true });
  await page.setViewportSize(usual);
}
