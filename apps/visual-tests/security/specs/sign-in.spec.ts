/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { setTimeout as sleep } from "node:timers/promises";
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { seed, slug } from "../src/app";
import { attachDiagnostics, enforceContentSecurityPolicy, watch } from "../src/enforce";

// Signing in through the real forms. They are HTML form posts to the API,
// which answers with a redirect; form-action applies to the post and, in
// Chrome, to where the redirect leads. A redirect off the page's origin is
// refused, and the sign-in silently does nothing.
//
// The browser follows those redirects itself, and Playwright does not route a
// redirected request again, so the page signed in to arrives straight from the
// edge (which enforces the same policy, but without the suite's Trusted Types
// mode). Each test checks that page, then reloads it through the suite.

const PASSWORD = "visual-regression";

/**
 * Every navigation of the page's main frame, same-document ones included.
 *
 * Sign-in lands on "/", which sends a signed-in visitor on to the workspace.
 * In 0.9.0-rc.1 that hand-off never finished: the sign-in page pushed the
 * workspace on every render, about 4,000 times in 15 seconds, with the
 * renderer at 100% CPU (FORK.md row 230). The address bar showed the
 * workspace throughout, so a URL assertion passed, and the reload that
 * follows broke the loop.
 */
function countNavigations(page: Page) {
  const urls: string[] = [];
  page.on("framenavigated", (frame) => {
    if (frame === page.mainFrame()) urls.push(new URL(frame.url()).pathname);
  });
  return urls;
}

/**
 * After the landing, the page must stay idle: no further navigation over a
 * fixed window. Deliberately a wait, not a readiness check -- there is nothing
 * to wait *for*; the assertion is that nothing happens. The loop made a
 * navigation every few milliseconds, so this window catches it with room to spare.
 */
const IDLE_WINDOW_MS = 1500;

async function expectNoFurtherNavigation(navigations: string[]) {
  const settled = navigations.length;
  await sleep(IDLE_WINDOW_MS);
  expect(navigations, "navigations during the idle window after landing").toHaveLength(settled);
}

/** The workspace home has rendered: a page the loop never committed. */
async function expectWorkspaceHome(page: Page) {
  await expect(page.getByRole("main").last().getByText(seed.sharedLinks.visible[0]).first()).toBeVisible();
}

test.beforeEach(async ({ context }) => {
  await enforceContentSecurityPolicy(context);
});

test.afterEach(async ({ page }, testInfo) => {
  await attachDiagnostics(page, testInfo);
});

test("signing in to the web app with a password", async ({ page }) => {
  const reports = watch(page);
  await page.goto("/");
  await page.getByRole("textbox", { name: "Email" }).fill(seed.users.light.email);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("textbox", { name: "Password" }).fill(PASSWORD);
  const navigations = countNavigations(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(new RegExp(`/${slug}/`));
  // The landing settles: the workspace renders, reached by the post's
  // redirect to "/" and one replace from there. The loop made thousands.
  await expectWorkspaceHome(page);
  expect(navigations.filter((path) => path === `/${slug}/`).length).toBe(1);
  expect(navigations.length).toBeLessThanOrEqual(4);
  await expectNoFurtherNavigation(navigations);
  await reports.expectNoViolations();
  await page.reload();
  await expect(page.getByRole("main").last()).toBeVisible();

  // A signed-in visitor opening "/" is sent on the same way.
  const fromRoot = countNavigations(page);
  await page.goto("/");
  await expect(page).toHaveURL(new RegExp(`/${slug}/`));
  await expectWorkspaceHome(page);
  expect(fromRoot.filter((path) => path === `/${slug}/`).length).toBe(1);
  expect(fromRoot.length).toBeLessThanOrEqual(4);
  await expectNoFurtherNavigation(fromRoot);

  await reports.expectClean();
  expect(reports.observations).toEqual([]);
});

test("signing in to the instance console with a password", async ({ page }) => {
  const reports = watch(page);
  await page.goto("/god-mode/");
  await page.getByRole("textbox", { name: "Email" }).fill(seed.users.admin.email);
  await page.getByRole("textbox", { name: "Password" }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  // The console asks for a security key next (the seeded admin has none);
  // reaching that screen means the post and its redirect were allowed.
  await expect(page).not.toHaveURL(/\/god-mode\/?$/);
  await expect(page).toHaveURL(/\/god-mode\//);
  await expect(page.getByRole("heading", { name: "Register a security key" })).toBeVisible();
  await reports.expectNoViolations();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Register a security key" })).toBeVisible();

  await reports.expectClean();
  expect(reports.observations).toEqual([]);
});

test("signing in to a published board with a password", async ({ page }) => {
  const reports = watch(page);
  await page.goto("/spaces/");
  await page.getByRole("textbox", { name: "Email" }).fill(seed.users.light.email);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("textbox", { name: "Password" }).fill(PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("button", { name: "VR Light" })).toBeVisible();
  await reports.expectNoViolations();
  await page.reload();
  await expect(page.getByRole("button", { name: "VR Light" })).toBeVisible();

  await reports.expectClean();
  expect(reports.observations).toEqual([]);
});
