/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Locator, Page } from "@playwright/test";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * The peek of a work item on a board stays open while one of its menus, pickers or popovers is used,
 * wherever in it the mouse lands. A press anywhere else on the page still closes the peek.
 *
 * No screenshots, and nothing reaches the seeded state: the question is what is open after the press.
 */

/** The peek of the first work item, opened from its card. */
async function peekOnBoard(page: Page): Promise<Locator> {
  const seed = fixtures();
  await page.route(/\/user-properties\/$/, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch();
    const body = await response.json();
    body.display_filters = { ...body.display_filters, layout: "kanban", group_by: "state", sub_group_by: null };
    return route.fulfill({ response, json: body });
  });
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues/`);
  await page.getByText(seed.workItems[0], { exact: true }).first().click();
  const peek = page.locator("#full-screen-portal [class*='md:w-[50%]']").first();
  await expect(peek.getByText(seed.comment, { exact: true }).first()).toBeVisible();
  return peek;
}

const addSubItem = (peek: Locator) => peek.getByRole("button", { name: "Add sub-work item" }).first();

for (const [entry, title] of [
  ["Create new", "Create new work item"],
  ["Add existing", "Type to search"],
] as const) {
  for (const part of ["text", "empty part", "icon"] as const) {
    test(`"${entry}" of a sub-work item opens its dialog: ${part}`, async ({ asUser }) => {
      const page = await asUser("light");
      const peek = await peekOnBoard(page);
      await addSubItem(peek).click();
      const row = page.getByRole("menuitem", { name: entry });
      await expect(row).toBeVisible();
      if (part === "text") await row.getByText(entry).click();
      else if (part === "icon") await row.locator("svg").first().click();
      else {
        const { width, height } = (await row.boundingBox())!;
        await row.click({ position: { x: width - 4, y: height / 2 } });
      }
      const dialog = page.getByRole("dialog");
      await expect(dialog.getByText(title).or(dialog.getByPlaceholder(title)).first()).toBeVisible();
      await expect(peek).toBeVisible();
    });
  }
}

test("a day of the date picker is saved and the peek stays", async ({ asUser }) => {
  const page = await asUser("light");
  const peek = await peekOnBoard(page);
  await page.route(/\/issues\/[^/]+\/$/, (route) =>
    route.request().method() === "PATCH" ? route.fulfill({ status: 204 }) : route.fallback()
  );
  await peek.getByRole("button", { name: "Start date" }).first().click();
  const saved = page.waitForRequest((request) => request.method() === "PATCH");
  await page.getByRole("gridcell").getByText("15", { exact: true }).first().click();
  expect((await saved).postDataJSON().start_date).toMatch(/-15$/);
  await expect(peek).toBeVisible();
});

for (const withMenu of [false, true]) {
  test(`a press on another card closes the peek${withMenu ? " and its open menu" : ""}`, async ({ asUser }) => {
    const page = await asUser("light");
    const seed = fixtures();
    const peek = await peekOnBoard(page);
    if (withMenu) await addSubItem(peek).click();
    await expect(page.getByRole("menu")).toHaveCount(withMenu ? 1 : 0);
    const { x, y } = (await page.getByText(seed.workItems[2], { exact: true }).first().boundingBox())!;
    await page.mouse.click(x + 5, y + 5);
    // The other card may open its own peek, so look for what only the first one shows
    await expect(page.getByText(seed.comment, { exact: true })).toHaveCount(0);
    await expect(page.getByRole("menu")).toHaveCount(0);
  });
}
