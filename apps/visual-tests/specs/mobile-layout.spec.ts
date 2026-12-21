/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { devices, type Page } from "@playwright/test";
import { capture } from "../src/capture.js";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * The phone layout, captured full-viewport on purpose: each story is about
 * what fits on the screen and what covers what.
 *
 * - The sidebar starts collapsed. Opened, it lies above the page headers, so
 *   its own toggle stays reachable and closes it.
 * - The work items header's layout button shows the active layout's icon.
 * - The project tab bar keeps its overflow menu in view, showing no tab
 *   rather than forcing one that pushes the menu out.
 * - The bottom of a settings page can be scrolled into view below the mobile
 *   settings bar, and the settings menu closes once an item is chosen.
 *
 * The tab bar exists only in tabbed project navigation. The seed keeps the
 * default (accordion), so these stories serve the preference as tabbed from
 * the response instead of writing it, which keeps them read-only.
 */

// A phone, not a narrow desktop window: the sidebar decides it is a mobile
// overlay from the user agent, so a desktop browser at phone width keeps it in
// the page flow and squeezes the content beside it. The descriptor brings the
// Android user agent, touch and mobile viewport handling; the viewport and the
// scale are re-asserted after the spread, as in playwright.config.ts.
test.use({ ...devices["Pixel 5"], viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });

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

/** The first seeded work item's row in the list. */
function firstWorkItemRow(page: Page) {
  return page.getByRole("link").filter({ hasText: fixtures().workItems[0] }).first();
}

/** The project's work items on a phone, in tabbed navigation, waited on until the list and the tab bar render. */
async function projectWorkItemsOnPhone(page: Page): Promise<void> {
  const seed = fixtures();
  await withTabbedNavigation(page);
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues`);
  await expect(firstWorkItemRow(page)).toBeVisible();
  // The tab bar's project switcher; the tabs beside it are measured once it has mounted.
  await expect(page.getByRole("button", { name: /^Projects, / })).toBeVisible();
}

/** Open the sidebar from the tab bar, after checking that the page opened with it collapsed. */
async function openSidebar(page: Page): Promise<void> {
  const expand = page.getByRole("button", { name: "Expand sidebar" });
  await expect(expand).toBeVisible();
  await expect(page.getByRole("button", { name: "Collapse sidebar" })).toBeHidden();
  await expand.click();
}

/** The main sidebar, waited on until its personal entries have settled. */
async function settledSidebar(page: Page) {
  // Scoped to the main sidebar: the same links exist in the peek view, which
  // is present in the DOM whether or not it is on screen. The personal entries
  // arrive item by item and re-sort as they land; once all three are present
  // the order is fixed.
  const sidebar = page.getByLabel("Main sidebar");
  await Promise.all(
    ["Drafts", "Your work", "Stickies"].map((entry) => expect(sidebar.getByRole("link", { name: entry })).toBeVisible())
  );
  return sidebar;
}

test("the sidebar on a phone lies above the project tab bar", async ({ asUser }) => {
  const page = await asUser("light");
  await projectWorkItemsOnPhone(page);
  await openSidebar(page);
  const sidebar = await settledSidebar(page);

  // Its own toggle is the control the tab bar used to cover.
  await capture(page, "mobile-sidebar-open", { ready: sidebar.getByRole("button", { name: "Collapse sidebar" }) });
});

test("the project tab bar on a phone", async ({ asUser }) => {
  const page = await asUser("light");
  await projectWorkItemsOnPhone(page);
  await openSidebar(page);
  const sidebar = await settledSidebar(page);

  // A click, not a forced one: it fails if anything lies on top of the sidebar's toggle.
  await sidebar.getByRole("button", { name: "Collapse sidebar" }).click();
  // The tab bar offers the toggle back once the sidebar is closed.
  await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();

  await capture(page, "mobile-project-work-items", { ready: firstWorkItemRow(page) });
});

test("the bottom of a settings page on a phone", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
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
  await page.goto(`/${seed.workspace.slug}/settings`);

  await page.getByRole("button", { name: "Toggle settings menu" }).click();
  // The desktop sidebar holds the same link but is hidden on a phone, so only the menu's copy is visible.
  const members = page.getByRole("link", { name: "Members", exact: true });
  await expect(members).toBeVisible();
  await members.click();

  await expect(page).toHaveURL(new RegExp(`/${seed.workspace.slug}/settings/members/?$`));
  await expect(members).toBeHidden();
});
