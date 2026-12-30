/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Locator, Page } from "@playwright/test";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * The edit dialog of a work item whose row leaves its list or group during the
 * save, because a part of the edit is shown before the server answers. And a
 * copy, whose description the row does not have.
 *
 * The work item's own update is answered here and the module's request is
 * refused after a while, so nothing reaches the seeded state. No screenshots:
 * the question is whether the dialog and what was typed are still there.
 */

const TITLE = "Edited while the row moves";

/** Serve the work items of `path` grouped by `groupBy`, in `layout`. */
async function withGrouping(page: Page, layout: "list" | "kanban", groupBy: string | null): Promise<void> {
  await page.route(/\/user-properties\/$/, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch();
    const body = await response.json();
    body.display_filters = { ...body.display_filters, layout, group_by: groupBy, sub_group_by: null };
    return route.fulfill({ response, json: body });
  });
}

/** Answer the save: the work item is saved, its modules are refused once `refuse` is called. */
async function answerSave(page: Page): Promise<{ refuse: () => void; asked: Promise<void> }> {
  let refuse!: () => void;
  let ask!: () => void;
  const refused = new Promise<void>((resolve) => (refuse = resolve));
  const asked = new Promise<void>((resolve) => (ask = resolve));
  await page.route(/\/issues\/[^/]+\/$/, (route) =>
    route.request().method() === "PATCH" ? route.fulfill({ status: 204 }) : route.fallback()
  );
  await page.route(/\/issues\/[^/]+\/modules\/$/, async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    ask();
    await refused;
    return route.fulfill({ status: 500, json: {} });
  });
  return { refuse, asked };
}

async function open(page: Page, name: string, entry: "Edit" | "Make a copy"): Promise<Locator> {
  const row = page.locator('[id^="issue-"]').filter({ hasText: name }).first();
  await row.click({ button: "right" });
  await page.getByRole("menuitem", { name: entry, exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator(".ProseMirror")).toBeVisible();
  return dialog;
}

async function edit(page: Page, name: string): Promise<Locator> {
  const dialog = await open(page, name, "Edit");
  await dialog.getByRole("textbox").first().fill(TITLE);
  return dialog;
}

async function pick(page: Page, dialog: Locator, field: RegExp, option: string): Promise<void> {
  await dialog.getByRole("button", { name: field }).first().click();
  await page.getByRole("option", { name: option }).first().click();
}

/** The module picker stays open for more. Escape goes to its own field: anywhere else it closes the dialog. */
async function pickModule(page: Page, dialog: Locator, field: RegExp): Promise<void> {
  await pick(page, dialog, field, fixtures().module.name);
  await page.getByPlaceholder("Search modules").press("Escape");
  await expect(page.getByRole("option")).toHaveCount(0);
}

/** Save, look at the dialog while the row is away and after the refusal, then close it. */
async function saveAndKeep(page: Page, dialog: Locator, moved: () => Promise<void>): Promise<void> {
  const { refuse, asked } = await answerSave(page);
  await dialog.getByRole("button", { name: "Update", exact: true }).click();
  await asked;
  await moved();
  await expect(dialog.getByRole("textbox").first()).toHaveValue(TITLE);
  refuse();
  await expect(page.getByText("this part was not: Modules").first()).toBeVisible();
  await expect(dialog.getByRole("textbox").first()).toHaveValue(TITLE);
  await expect(dialog.getByRole("button", { name: "Update", exact: true })).toBeEnabled();
  await dialog.getByRole("button", { name: "Discard" }).click();
  await expect(dialog).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => document.activeElement?.tagName)).not.toBe("BODY");
}

test("stays when the module is removed on the module's page", async ({ asUser }) => {
  const page = await asUser("light");
  const seed = fixtures();
  // The seeded module is empty: serve the project's work items as its own.
  const inModule = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(inModule);
    if (value === null || typeof value !== "object") return value;
    const entries = Object.entries(value).map(([key, item]) => [
      key,
      key === "module_ids" ? [seed.module.id] : inModule(item),
    ]);
    return Object.fromEntries(entries) as unknown;
  };
  await withGrouping(page, "list", null);
  await page.route(
    (url) => /\/issues\/([^/]+\/)?$/.test(url.pathname),
    async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const url = new URL(route.request().url());
      url.searchParams.delete("module");
      const response = await route.fetch({ url: url.toString() });
      return route.fulfill({ response, json: inModule(await response.json()) });
    }
  );
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/modules/${seed.module.id}`);
  const dialog = await edit(page, seed.workItems[0]);
  await pickModule(page, dialog, new RegExp(seed.module.name));

  await saveAndKeep(page, dialog, () =>
    expect(page.locator('[id^="issue-"]').filter({ hasText: TITLE })).toHaveCount(0)
  );
});

test("stays when the priority changes in a list grouped by priority", async ({ asUser }) => {
  const page = await asUser("light");
  const seed = fixtures();
  await withGrouping(page, "list", "priority");
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues`);
  const dialog = await edit(page, seed.workItems[0]);
  await pick(page, dialog, /^(Priority|Urgent)/, "Low");
  await pickModule(page, dialog, /^Modules/);

  await saveAndKeep(page, dialog, () =>
    expect(page.locator('[id^="issue-"]').filter({ hasText: TITLE }).getByText("Low")).toBeVisible()
  );
});

test("stays when the module changes on a board grouped by module", async ({ asUser }) => {
  const page = await asUser("light");
  const seed = fixtures();
  await withGrouping(page, "kanban", "module");
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues`);
  const dialog = await edit(page, seed.workItems[0]);
  await pickModule(page, dialog, /^Modules/);

  await saveAndKeep(page, dialog, () =>
    expect(page.locator('[id^="issue-"]').filter({ hasText: TITLE }).getByText(seed.module.name)).toBeVisible()
  );
});

test("keeps the description of a copy when the save fails", async ({ asUser }) => {
  const page = await asUser("light");
  const seed = fixtures();
  const text = "What the source says";
  await withGrouping(page, "list", null);
  const sent: { name: string; description_html: string }[] = [];
  await page.route(
    (url) => /\/issues\/([^/]+\/)?$/.test(url.pathname),
    async (route) => {
      const request = route.request();
      if (request.method() === "POST") {
        sent.push(request.postDataJSON());
        return route.fulfill({ status: 500, json: {} });
      }
      // Only the work item itself has a description, not the row of a list.
      if (request.method() !== "GET" || !/\/issues\/[^/]+\/$/.test(new URL(request.url()).pathname))
        return route.fallback();
      const response = await route.fetch();
      return route.fulfill({ response, json: { ...(await response.json()), description_html: `<p>${text}</p>` } });
    }
  );
  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues`);
  const dialog = await open(page, seed.workItems[0], "Make a copy");
  await expect(dialog.locator(".ProseMirror")).toHaveText(text);
  await dialog.getByRole("textbox").first().fill(TITLE);

  const save = dialog.getByRole("button", { name: "Save", exact: true });
  for (let attempt = 1; attempt <= 2; attempt++) {
    // oxlint-disable-next-line eslint/no-await-in-loop -- one save after the other
    await save.click();
    // oxlint-disable-next-line eslint/no-await-in-loop
    await expect.poll(() => sent.length).toBe(attempt);
    // oxlint-disable-next-line eslint/no-await-in-loop
    await expect(save).toBeEnabled();
    // oxlint-disable-next-line eslint/no-await-in-loop
    await expect(dialog.locator(".ProseMirror")).toHaveText(text);
  }
  for (const payload of sent) {
    expect(payload.name).toBe(TITLE);
    expect(payload.description_html).toContain(text);
  }
});
