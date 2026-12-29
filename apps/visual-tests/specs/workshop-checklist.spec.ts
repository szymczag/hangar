/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { devices, type Locator, type Page } from "@playwright/test";
import { capture } from "../src/capture.js";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * The "Checklist" field of the work item dialog when the type is Workshop, with
 * its tasks shown, on a desktop and on a phone.
 *
 * The seed has no checklist templates and creating them is a write, so the list
 * is answered here. Nothing is saved.
 */

const item = (n: number, title: string, offset_days: number, assignee_mode: string) => ({
  id: `20000000-0000-4000-8000-00000000001${n}`,
  position: n,
  title,
  description: "",
  assignee_id: null,
  assignee_mode,
  role_id: null,
  offset_days,
});
const TEMPLATES = [
  {
    id: "20000000-0000-4000-8000-000000000021",
    name: "On site",
    is_default: true,
    items: [
      item(0, "Book the room", -30, "unassigned"),
      item(1, "Send the joining instructions", -1, "workshop_trainer"),
      item(2, "Collect the feedback", 2, "unassigned"),
    ],
  },
  {
    id: "20000000-0000-4000-8000-000000000022",
    name: "Online",
    is_default: false,
    items: [item(3, "Test the stream", -1, "workshop_trainer")],
  },
];

/** The dialog for a new work item, its type changed to Workshop and the default checklist's tasks shown. */
async function newWorkshop(page: Page): Promise<Locator> {
  const seed = fixtures();
  await page.route(
    (url) => url.pathname.endsWith("/capacity/checklist-templates/"),
    (route) => (route.request().method() === "GET" ? route.fulfill({ json: { results: TEMPLATES } }) : route.fallback())
  );
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues/`);
  await expect(page.getByRole("link").filter({ hasText: seed.workItems[0] }).first()).toBeVisible();
  // The header's button is "Work item" on a phone.
  await page
    .getByRole("button", { name: /^(Add work item|Work item)$/ })
    .first()
    .click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator(".ProseMirror")).toBeVisible();
  await expect(dialog.getByRole("combobox", { name: "Checklist" })).toHaveCount(0);
  await dialog.getByRole("button", { name: /^Work item type/ }).click();
  await page.getByRole("option", { name: "Workshop" }).click();
  await expect(dialog.getByRole("combobox", { name: "Checklist" })).toContainText("On site (default)");
  await dialog.getByRole("button", { name: "Show tasks" }).click();
  await dialog.getByText("Collect the feedback").scrollIntoViewIfNeeded();
  await page.mouse.move(0, 0);
  return dialog;
}

test("the checklist of a new Workshop", async ({ asUser }) => {
  const page = await asUser("light");
  const dialog = await newWorkshop(page);

  await capture(page, "workshop-checklist-dialog", { ready: dialog.getByText("Collect the feedback"), target: dialog });
});

test.describe("on a phone", () => {
  // As in mobile-layout.spec.ts: the descriptor brings the user agent and touch.
  const { defaultBrowserType: _browser, ...phone } = devices["Pixel 5"];
  test.use({ ...phone, viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });

  test("the checklist of a new Workshop", async ({ asUser }) => {
    const page = await asUser("light");
    const dialog = await newWorkshop(page);

    await capture(page, "workshop-checklist-dialog-phone", {
      ready: dialog.getByText("Collect the feedback"),
      target: dialog,
    });
  });
});
