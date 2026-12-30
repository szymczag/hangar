/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { devices, type Locator, type Page } from "@playwright/test";
import { capture } from "../src/capture.js";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * Messages at phone width (#854): at the top of the screen, above an open
 * dialog, otherwise below the page header, so that they cover neither the
 * dialog's Save and Discard nor the page's own buttons.
 */

// As in mobile-layout.spec.ts: the descriptor brings the user agent and touch.
test.use({ ...devices["Pixel 5"], viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });

const REASON =
  "The work item could not be saved, because one of its trainers is no longer a member of this project. Choose another trainer and try again.";

// "Work item" on a narrow page, "Add work item" on a wide one.
const ADD = /^(Add work item|Work item)$/;

const message = (page: Page) => page.getByRole("region", { name: "Notifications" }).locator("> div").first();

async function boxOf(locator: Locator) {
  const box = await locator.boundingBox();
  if (!box) throw new Error("not on the page");
  return box;
}

/** A tap in the middle of the element reaches it, not something above it. */
const isFree = (locator: Locator) =>
  locator.evaluate((element) => {
    const { x, y, width, height } = element.getBoundingClientRect();
    return element.contains(document.elementFromPoint(x + width / 2, y + height / 2));
  });

async function openWorkItems(page: Page): Promise<void> {
  const seed = fixtures();
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues/`);
  await expect(page.getByRole("link").filter({ hasText: seed.workItems[0] }).first()).toBeVisible();
}

async function openDialog(page: Page): Promise<Locator> {
  await openWorkItems(page);
  await page.getByRole("button", { name: ADD }).first().click();
  return page.getByRole("dialog").filter({ has: page.locator(".ProseMirror") });
}

/** A new work item whose save the server answers with an error. */
async function failToSave(page: Page, type: "Task" | "Workshop"): Promise<Locator> {
  const seed = fixtures();
  await page.route(
    (url) => url.pathname.endsWith(`/projects/${seed.project.id}/issues/`),
    (route) =>
      route.request().method() === "POST" ? route.fulfill({ status: 500, json: { error: REASON } }) : route.fallback()
  );
  const dialog = await openDialog(page);
  if (type === "Workshop") {
    await dialog.getByRole("button", { name: /^Work item type/ }).click();
    await page.getByRole("option", { name: "Workshop" }).click();
  }
  await dialog.getByPlaceholder("Title").fill("Network security workshop");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(message(page)).toContainText(REASON);
  return dialog;
}

for (const persona of ["light", "dark"] as const) {
  test(`a failed save leaves Save and Discard free, ${persona}`, async ({ asUser }) => {
    const page = await asUser(persona);
    const dialog = await failToSave(page, "Workshop");
    const save = dialog.getByRole("button", { name: "Save", exact: true });
    await expect(save).toBeEnabled();
    await expect.poll(async () => (await boxOf(message(page))).height).toBeGreaterThan(100);

    expect(await isFree(save)).toBe(true);
    expect(await isFree(dialog.getByRole("button", { name: "Discard" }))).toBe(true);
    await expect.poll(async () => (await boxOf(message(page))).y).toBe(8);
    // Hold the message: it goes away by itself after eight seconds.
    await message(page).hover();
    await capture(page, `failed-save-phone-${persona}`, { ready: message(page) });
  });
}

/** Answers a create without saving anything. */
async function answerCreates(page: Page): Promise<void> {
  const { project } = fixtures();
  let created = 0;
  await page.route(
    (url) => url.pathname.endsWith(`/projects/${project.id}/issues/`),
    (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      created += 1;
      const id = `20000000-0000-4000-8000-00000000003${created}`;
      return route.fulfill({
        status: 201,
        json: { id, name: "New", project_id: project.id, sequence_id: 90 + created },
      });
    }
  );
}

test("several messages stay clear of the dialog's buttons", async ({ asUser }) => {
  const page = await asUser("light");
  await answerCreates(page);
  const dialog = await openDialog(page);
  const save = dialog.getByRole("button", { name: "Save", exact: true });
  const messages = page.getByRole("region", { name: "Notifications" }).locator("> div");
  const title = dialog.getByPlaceholder("Title");
  await dialog.getByText("Create more").click();
  for (const count of [1, 2, 3]) {
    // oxlint-disable-next-line eslint/no-await-in-loop -- one save after the other
    await title.fill("New");
    // Without the pointer, which holds the messages: they go away by themselves after five seconds.
    // oxlint-disable-next-line eslint/no-await-in-loop
    await save.dispatchEvent("click");
    // oxlint-disable-next-line eslint/no-await-in-loop
    await expect(messages).toHaveCount(count);
    // oxlint-disable-next-line eslint/no-await-in-loop
    await messages.first().hover();
    // The dialog sets its fields for the next one after the message; until then the button says "Saving".
    // oxlint-disable-next-line eslint/no-await-in-loop
    await expect(save).toBeEnabled();
  }

  // Held, they open into a list, which runs down from the top.
  await expect
    .poll(async () => (await boxOf(messages.nth(2))).y)
    .toBeGreaterThan((await boxOf(messages.nth(1))).y + 40);
  expect((await boxOf(messages.first())).y).toBe(8);
  expect(await isFree(save)).toBe(true);
  await capture(page, "several-messages-phone", { ready: messages.first() });
});

test("a message on a page leaves its header free", async ({ asUser }) => {
  const page = await asUser("light");
  // The seeded notice would push the page down.
  await page.route("**/api/maintenance/", (route) => route.fulfill({ json: { active: false, message: "" } }));
  await answerCreates(page);
  const dialog = await openDialog(page);
  await dialog.getByPlaceholder("Title").fill("New");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).toHaveCount(0);

  await expect.poll(async () => (await boxOf(message(page))).y).toBe(96);
  expect(await isFree(page.getByRole("button", { name: "Work item", exact: true }).first())).toBe(true);
  expect(await isFree(page.getByRole("button", { name: "Open user menu" }))).toBe(true);
  await message(page).hover();
  await capture(page, "message-phone", { ready: message(page) });
});

test("a message leaves the page header free below the maintenance bar", async ({ asUser }) => {
  const page = await asUser("light");
  await answerCreates(page);
  const dialog = await openDialog(page);
  await expect(page.getByRole("status").filter({ hasText: /Maintenance/ })).toBeVisible();
  await dialog.getByPlaceholder("Title").fill("New");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).toHaveCount(0);

  // Held, or it goes away by itself.
  await message(page).hover();
  expect(await isFree(page.getByRole("button", { name: ADD }).first())).toBe(true);
  // As far below the top of the page as without the bar.
  const pageTop = (await boxOf(page.locator(".desktop-app-container > main"))).y;
  expect(pageTop).toBeGreaterThan(0);
  await expect.poll(async () => (await boxOf(message(page))).y).toBe(pageTop + 96);
  await capture(page, "message-phone-maintenance-bar", { ready: message(page) });
});

test("a failed save leaves Save and Discard free on a phone held sideways", async ({ asUser }) => {
  const page = await asUser("light");
  await page.setViewportSize({ width: 844, height: 390 });
  const dialog = await failToSave(page, "Task");
  const save = dialog.getByRole("button", { name: "Save", exact: true });
  await expect(save).toBeEnabled();
  await expect.poll(async () => (await boxOf(message(page))).height).toBeGreaterThan(100);

  expect(await isFree(save)).toBe(true);
  expect(await isFree(dialog.getByRole("button", { name: "Discard" }))).toBe(true);
  await message(page).hover();
  await capture(page, "failed-save-phone-sideways", { ready: message(page) });
});
