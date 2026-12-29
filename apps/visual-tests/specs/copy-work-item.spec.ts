/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { devices, type Locator, type Page } from "@playwright/test";
import { capture } from "../src/capture.js";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * "Make a copy" of a work item that has sub-work items: the dialog's switch for
 * copying them, on a desktop and on a phone.
 *
 * No seeded work item has sub-work items, and giving one some would move the
 * baselines of every list. The responses count three instead. Nothing is saved.
 */

/** The response with three sub-work items counted on the first work item, wherever it appears. */
function countSubItems(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(countSubItems);
  if (value === null || typeof value !== "object") return value;
  const entries = Object.entries(value).map(([key, item]) => [key, countSubItems(item)]);
  const copy = Object.fromEntries(entries) as Record<string, unknown>;
  return copy.name === fixtures().workItems[0] ? { ...copy, sub_issues_count: 3 } : copy;
}

/** The copy dialog of the first work item, opened from its row in the project's list or from its peek. */
async function copyDialog(page: Page, from: "row" | "peek"): Promise<Locator> {
  const seed = fixtures();
  await page.route(
    (url) => /\/api\/workspaces\/[^/]+\/projects\/[^/]+\/issues\/([^/]+\/)?$/.test(url.pathname),
    async (route) => {
      // A write goes on to the context's guard, which refuses and reports it.
      if (route.request().method() !== "GET") {
        await route.fallback();
        return;
      }
      const response = await route.fetch();
      await route.fulfill({ response, json: countSubItems(await response.json()) });
    }
  );
  // The dialog loads the original's sub-work items and counts them again.
  await page.route(/\/issues\/[^/]+\/sub-issues\/$/, (route) =>
    route.fulfill({
      json: {
        state_distribution: {},
        sub_issues: [1, 2, 3].map((n) => ({ id: `sub-${n}`, name: `Step ${n}`, project_id: seed.project.id })),
      },
    })
  );
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues/`);
  const row = page.getByRole("link").filter({ hasText: seed.workItems[0] }).first();
  if (from === "row") {
    await row.getByRole("button", { name: "More actions" }).first().click();
  } else {
    await row.getByText(seed.workItems[0]).click();
    const peek = page.locator("#full-screen-portal");
    // Each comment has an "Options" menu too. The header is the innermost block with this one and the close button.
    const options = page.getByRole("button", { name: "Options", exact: true });
    const header = peek
      .locator("div")
      .filter({ has: page.getByRole("button", { name: "Close the peek view" }) })
      .filter({ has: options })
      .last();
    await header.locator(options).click();
  }
  await page.getByRole("menuitem", { name: "Make a copy" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("switch", { name: "Copy sub-work items too (3)" })).toBeChecked();
  // The editor's code and the type's custom properties arrive after the dialog.
  await expect(dialog.locator(".ProseMirror")).toBeVisible();
  await expect(dialog.getByText(seed.properties[0], { exact: true }).first()).toBeVisible();
  await page.mouse.move(0, 0);
  return dialog;
}

test("the copy dialog of a work item with sub-work items", async ({ asUser }) => {
  const page = await asUser("light");
  const dialog = await copyDialog(page, "peek");

  await capture(page, "copy-work-item-dialog", { ready: dialog.getByRole("switch").first(), target: dialog });
});

test.describe("on a phone", () => {
  // As in mobile-layout.spec.ts: the descriptor brings the user agent and touch.
  const { defaultBrowserType: _browser, ...phone } = devices["Pixel 5"];
  test.use({ ...phone, viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });

  test("the copy dialog of a work item with sub-work items", async ({ asUser }) => {
    const page = await asUser("light");
    const dialog = await copyDialog(page, "row");

    await capture(page, "copy-work-item-dialog-phone", { ready: dialog.getByRole("switch").first(), target: dialog });
  });
});
