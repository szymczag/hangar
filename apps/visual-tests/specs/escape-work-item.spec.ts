/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Locator, Page } from "@playwright/test";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * Escape in the work item dialog while nothing in it has the focus. It used to
 * drop an edit without a question, and to close the peek behind the dialog.
 *
 * No screenshots: the question is what is still there. Nothing is saved.
 */

const TITLE = "Typed before Escape";

async function rowIn(page: Page): Promise<Locator> {
  const seed = fixtures();
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues`);
  return page.locator('a[id^="issue-"]').filter({ hasText: seed.workItems[0] }).first();
}

const pressOutside = async (page: Page) => {
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press("Escape");
};

/** Type a title, press Escape outside the fields, then go on in the same dialog. */
async function typeAndEscape(page: Page): Promise<void> {
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator(".ProseMirror")).toBeVisible();
  const title = dialog.getByRole("textbox").first();
  await title.fill(TITLE);
  await pressOutside(page);
  // A dialog on its way out still shows the title for a moment, but no longer opens a menu.
  await dialog
    .getByRole("button", { name: /^Priority/ })
    .first()
    .click();
  await page.getByRole("option", { name: "Low" }).click();
  await expect(title).toHaveValue(TITLE);
}

test("keeps an edit", async ({ asUser }) => {
  const page = await asUser("light");
  await (await rowIn(page)).click({ button: "right" });
  await page.getByRole("menuitem", { name: "Edit", exact: true }).click();
  await typeAndEscape(page);
});

test("keeps a copy and the peek behind it, which closes on its own Escape", async ({ asUser }) => {
  const page = await asUser("light");
  const seed = fixtures();
  await (await rowIn(page)).getByText(seed.workItems[0]).click();
  const close = page.getByRole("button", { name: "Close the peek view" });
  // Each comment has an "Options" menu too. The header is the innermost block with this one and the close button.
  const options = page.getByRole("button", { name: "Options", exact: true });
  const header = page.locator("#full-screen-portal div").filter({ has: close }).filter({ has: options }).last();
  await header.locator(options).click();
  await page.getByRole("menuitem", { name: "Make a copy" }).click();
  await typeAndEscape(page);

  await page.getByRole("dialog").getByRole("button", { name: "Discard" }).click();
  await page.getByRole("dialog", { name: "Save this draft?" }).getByRole("button", { name: "Discard" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(close).toBeVisible();
  // A message has the role of a dialog, but does not hold the peek open.
  await header.getByRole("button", { name: "Copy link", exact: true }).click();
  await expect(page.getByRole("dialog").or(page.getByRole("alertdialog")).first()).toBeVisible();
  await pressOutside(page);
  await expect(close).toHaveCount(0);
});
