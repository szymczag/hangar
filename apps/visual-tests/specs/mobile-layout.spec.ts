/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Page } from "@playwright/test";
import { capture } from "../src/capture.js";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * The phone layout, captured full-viewport on purpose: each story is about
 * what fits on the screen and what covers what.
 *
 * - The project tab bar shows only its overflow menu when no tab fits beside
 *   it, instead of forcing one tab and pushing the menu out of view.
 * - The sidebar, opened from the tab bar, lies above the page headers, so its
 *   own toggle stays reachable.
 * - The bottom of a settings page can be scrolled into view below the mobile
 *   settings bar, and the settings menu closes once an item is chosen.
 *
 * The tab bar exists only in tabbed project navigation. The seed keeps the
 * default (accordion), so these stories serve the preference as tabbed from
 * the response instead of writing it, which keeps them read-only.
 */

const PHONE = { width: 390, height: 844 };

/** Serve the signed-in user's project navigation preference as tabbed. */
async function withTabbedNavigation(page: Page): Promise<void> {
  await page.route(
    (url) => /\/api\/workspaces\/[^/]+\/user-properties\/$/.test(url.pathname),
    async (route) => {
      // A write goes on to the context's guard, which refuses and reports it.
      if (route.request().method() !== "GET") {
        await route.fallback();
        return;
      }
      const response = await route.fetch();
      const body = (await response.json()) as Record<string, unknown>;
      await route.fulfill({ response, json: { ...body, navigation_control_preference: "TABBED" } });
    }
  );
}

/** The project's work items on a phone, in tabbed navigation, waited on until the list and the tab bar render. */
async function projectWorkItemsOnPhone(page: Page): Promise<void> {
  const seed = fixtures();
  await page.setViewportSize(PHONE);
  await withTabbedNavigation(page);
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues`);
  await expect(page.getByText(seed.workItems[0], { exact: false }).first()).toBeVisible();
  // The tab bar is measured after it mounts; once no tab is left beside the overflow menu, the layout is final.
  await expect(page.getByRole("tab")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "More actions" }).first()).toBeVisible();
}

test("the project tab bar on a phone", async ({ asUser }) => {
  const page = await asUser("light");
  await projectWorkItemsOnPhone(page);
  const seed = fixtures();

  await capture(page, "mobile-project-work-items", {
    ready: page.getByText(seed.workItems[0], { exact: false }).first(),
  });
});

test("the sidebar opened on a phone lies above the project tab bar", async ({ asUser }) => {
  const page = await asUser("light");
  await projectWorkItemsOnPhone(page);

  await page.getByRole("button", { name: "Expand sidebar" }).first().click();

  // Scoped to the main sidebar: the same links exist in the peek view, which
  // is present in the DOM whether or not it is on screen. The personal entries
  // arrive item by item and re-sort as they land; once all three are present
  // the order is fixed.
  const sidebar = page.getByLabel("Main sidebar");
  await Promise.all(
    ["Drafts", "Your work", "Stickies"].map((entry) => expect(sidebar.getByRole("link", { name: entry })).toBeVisible())
  );
  // The sidebar's own toggle is the control the tab bar used to cover.
  const collapse = page.getByRole("button", { name: "Collapse sidebar" }).first();

  await capture(page, "mobile-sidebar-open", { ready: collapse });
});

test("the bottom of a settings page on a phone", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  await page.setViewportSize(PHONE);
  await page.goto(`/${seed.workspace.slug}/settings`);

  // The last section of the page.
  const last = page
    .getByRole("main")
    .last()
    .getByText(
      "When deleting a workspace, all of the data and resources within that workspace will be permanently removed and cannot be recovered.",
      { exact: true }
    )
    .first();
  await expect(last).toBeVisible();

  // Every scrollable ancestor to its end. The page used to be the mobile
  // settings bar's height taller than its clipping parent, so its end stayed
  // below the screen however far it was scrolled.
  await last.evaluate((element) => {
    for (let node = element.parentElement; node; node = node.parentElement) {
      if (node.scrollHeight > node.clientHeight) node.scrollTop = node.scrollHeight;
    }
  });

  await capture(page, "mobile-settings-bottom", { ready: last });
});

test("the settings menu on a phone closes once an item is chosen", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  await page.setViewportSize(PHONE);
  await page.goto(`/${seed.workspace.slug}/settings`);

  await page.getByRole("button", { name: "Toggle settings menu" }).click();
  // The desktop sidebar holds the same link but is hidden on a phone, so only the menu's copy is visible.
  const members = page.getByRole("link", { name: "Members", exact: true });
  await expect(members).toBeVisible();
  await members.click();

  await expect(page).toHaveURL(new RegExp(`/${seed.workspace.slug}/settings/members/?$`));
  await expect(members).toBeHidden();
});
