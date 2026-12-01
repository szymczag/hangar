/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { expect, test } from "@playwright/test";
import { seed, slug } from "../src/app";
import { attachDiagnostics, enforceContentSecurityPolicy, watch } from "../src/enforce";

// The web app's reset link, followed in a real browser (FORK.md row 229). The
// page is served with Referrer-Policy: strict-origin and posts a native form
// to the API, so the request carries the page's Origin and must pass the API's
// CSRF check. The seed mints the link for the admin; setting a new password
// ends the admin's sessions, so this story runs in the suite's last project,
// once (playwright.config.ts).
//
// Rule: no story that runs before this project may complete an interactive
// sign-in as the admin. A completed sign-in updates the admin's last_login,
// which the reset token covers, and the seeded link would then be refused.
// The console sign-in story (sign-in.spec.ts) stops at the security key,
// before the login; sessions minted by the seed do not touch last_login.

const NEW_PASSWORD = "Tr0ub4dor&3-visual-web-reset";

test.beforeEach(async ({ context }) => {
  await enforceContentSecurityPolicy(context);
});

test.afterEach(async ({ page }, testInfo) => {
  await attachDiagnostics(page, testInfo);
});

test("resetting a password from the web app's reset link", async ({ page }) => {
  const { email, uidb64, token } = seed.webPasswordReset;
  const reports = watch(page);
  const query = new URLSearchParams({ uidb64, token, email });
  const response = await page.goto(`/accounts/reset-password/?${query}`);
  expect(response?.headers()["referrer-policy"]).toBe("strict-origin");

  const password = page.getByRole("textbox", { name: "Password", exact: true });
  await expect(password).toBeVisible();
  // The link is read once and leaves the address before anything is typed.
  await expect(page).not.toHaveURL(/token=|uidb64=/);
  expect(page.url()).not.toContain(token);
  await expect(page).toHaveURL(/email=/);

  await password.fill(NEW_PASSWORD);
  await page.getByRole("textbox", { name: "Confirm password" }).fill(NEW_PASSWORD);
  const submit = page.getByRole("button", { name: "Set password" });
  await expect(submit).toBeEnabled();
  await submit.click();

  // The API accepted the post (CSRF included) and sent the browser to sign-in,
  // which the web app serves at its root.
  await expect(page).not.toHaveURL(/reset-password|error_code=/);
  await expect(page.getByRole("textbox", { name: "Email" })).toBeEditable();
  // And says so: /sign-in keeps the API's success flag on its way to "/"
  // (FORK.md row 230), as space does.
  await expect(page.getByRole("status").filter({ hasText: "Your password has been reset." })).toBeVisible();
  await reports.expectNoViolations();

  // The new password signs in.
  await page.getByRole("textbox", { name: "Email" }).fill(email);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("textbox", { name: "Password" }).fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(new RegExp(`/${slug}/`));
  await reports.expectNoViolations();
});
