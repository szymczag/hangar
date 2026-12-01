/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { expect, test } from "@playwright/test";
import { seed } from "../src/app";
import { attachDiagnostics, enforceContentSecurityPolicy, watch } from "../src/enforce";

// A published board's reset link, followed in a real browser (FORK.md row 228).
// The page posts a native form to the API, so the request carries the page's
// Origin and must pass the API's CSRF check: under Referrer-Policy no-referrer
// the browser sends `Origin: null` and the reset is refused. The seed mints the
// link for the dark user, whom nothing uses after this story; it sets a new
// password, so the link works once per seed and the story runs in one project.

const NEW_PASSWORD = "Tr0ub4dor&3-visual-reset";

test.beforeEach(async ({ context }) => {
  await enforceContentSecurityPolicy(context);
});

test.afterEach(async ({ page }, testInfo) => {
  await attachDiagnostics(page, testInfo);
});

test("resetting a password from a published board's reset link", async ({ page }, testInfo) => {
  // The link works once per seed and the suite runs every spec under both
  // Trusted Types modes, so the story runs under the stricter one only.
  test.skip(testInfo.project.name !== "trusted-types-enforce", "the seeded reset link works once");
  const { email, uidb64, token } = seed.passwordReset;
  const reports = watch(page);
  const query = new URLSearchParams({ uidb64, token, email });
  const response = await page.goto(`/spaces/accounts/reset-password/?${query}`);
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

  // The API accepted the post (CSRF included) and sent the browser back to the
  // board's sign-in, which says so.
  await expect(page).toHaveURL(/\/spaces\/\?success=True$/);
  await expect(page.getByText("Your password has been reset.", { exact: false })).toBeVisible();
  await reports.expectNoViolations();

  // The new password signs in.
  await page.getByRole("textbox", { name: "Email" }).fill(email);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("textbox", { name: "Password" }).fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("button", { name: "VR Dark" })).toBeVisible();
  await reports.expectNoViolations();
});
