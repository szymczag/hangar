/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Locator, Page } from "@playwright/test";
import { capture } from "../src/capture.js";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * Work items that are only in an archived module or cycle, on a list and on a
 * board grouped by it (#848): they are in a column of their own.
 *
 * The seeded module and cycle hold no work items, because every row prints its
 * module and cycle, and archiving them would change the stories of their pages.
 * So the real answers are patched the way the API gives them for an archived
 * one: it is missing from the project's list, is in the archive's, and groups
 * the work items all the same.
 */

type Kind = "module" | "cycle";
type Layout = {
  layout: "list" | "kanban";
  group_by: string;
  sub_group_by: string | null;
  show_empty_groups?: boolean;
};
type Group = { results: Record<string, unknown>[] | Record<string, Group>; total_results: number };

const SERVER_GROUP: Record<Kind, string> = { module: "issue_module__module_id", cycle: "cycle_id" };

/** Move the first `count` work items of the None group into the archived one. */
function archiveGroup(groups: Record<string, Group>, id: string, count: number): void {
  const none = groups.None;
  if (!none || !Array.isArray(none.results) || none.results.length === 0) return;
  const moved = none.results.splice(0, count);
  none.total_results -= moved.length;
  groups[id] = { results: moved, total_results: moved.length };
}

async function withArchived(page: Page, kind: Kind, view: Layout): Promise<Locator> {
  const seed = fixtures();
  const { id, name } = kind === "module" ? seed.module : seed.cycles.completed;
  const project = `/api/workspaces/${seed.workspace.slug}/projects/${seed.project.id}`;
  const patch = (path: string, change: (body: any) => unknown) =>
    page.route(
      (url) => url.pathname === `${project}/${path}/`,
      async (route) => {
        // A write goes on to the context's guard, which refuses and reports it.
        if (route.request().method() !== "GET") return route.fallback();
        const response = await route.fetch();
        return route.fulfill({ response, json: change(await response.json()) });
      }
    );

  let archived: unknown[] = [];
  await patch(`${kind}s`, (rows: { id: string }[]) => {
    archived = rows.filter((row) => row.id === id).map((row) => ({ ...row, archived_at: seed.clock }));
    return rows.filter((row) => row.id !== id);
  });
  await patch(`archived-${kind}s`, () => archived);
  await patch("user-properties", (body) => ({
    ...body,
    display_filters: { ...body.display_filters, show_empty_groups: false, ...view },
  }));
  await page.route(
    (url) => url.pathname === `${project}/issues/` && url.searchParams.has("group_by"),
    async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as { results: Record<string, Group> };
      if (new URL(route.request().url()).searchParams.get("group_by") === SERVER_GROUP[kind])
        archiveGroup(body.results, id, 2);
      else Object.values(body.results).forEach((group) => archiveGroup(group.results as Record<string, Group>, id, 1));
      return route.fulfill({ response, json: body });
    }
  );

  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues`);
  const main = page.getByRole("main").last();
  await expect(main.getByText(name, { exact: true }).first()).toBeVisible();
  await expect(main.getByText("Archived", { exact: true }).first()).toBeVisible();
  await page.mouse.move(0, 0);
  return main;
}

/** The layouts offer "Add" for None only: nothing is created in the archived group. */
async function expectOneAdd(main: Locator): Promise<void> {
  await expect(main.getByRole("button", { name: "Add", exact: true })).toHaveCount(1);
}

test("the work item list grouped by an archived module", async ({ asUser }) => {
  const page = await asUser("light");
  const main = await withArchived(page, "module", { layout: "list", group_by: "module", sub_group_by: null });
  const heading = main.getByRole("button", { name: `${fixtures().module.name} (Archived)`, exact: true });
  await expect(heading).toContainText("2");
  await expectOneAdd(main);

  await capture(page, "archived-module-list", { ready: heading, target: main });
});

test("the work item board grouped by an archived cycle", async ({ asUser }) => {
  const page = await asUser("light");
  const main = await withArchived(page, "cycle", { layout: "kanban", group_by: "cycle", sub_group_by: null });
  await expectOneAdd(main);

  await capture(page, "archived-cycle-board", {
    ready: main.getByText(fixtures().cycles.completed.name, { exact: true }).first(),
    target: main,
  });
});

test("the work item board with an archived module as a swimlane", async ({ asUser }) => {
  const page = await asUser("light");
  const main = await withArchived(page, "module", { layout: "kanban", group_by: "state", sub_group_by: "module" });
  const band = main.getByRole("button", { name: `${fixtures().module.name} (Archived)`, exact: true });

  await capture(page, "archived-module-swimlane", { ready: band, target: main });
});

for (const layout of ["list", "kanban"] as const) {
  test(`nothing is dragged into or out of an archived cycle on a ${layout}`, async ({ asUser }) => {
    const page = await asUser("light");
    const writes: string[] = [];
    await page.route("**/api/**", (route) => {
      if (route.request().method() === "GET") return route.fallback();
      writes.push(new URL(route.request().url()).pathname);
      return route.abort();
    });
    const main = await withArchived(page, "cycle", {
      layout,
      group_by: "cycle",
      sub_group_by: null,
      show_empty_groups: true,
    });
    const archivedItem = main.getByText("Draft the onboarding guide", { exact: true });
    const otherItem = main.getByText("Audit the export pipeline", { exact: true });
    const { id, name } = fixtures().cycles.draft;
    // A board column takes a drop below its header.
    const activeGroup = layout === "list" ? main.getByText(name, { exact: true }) : main.locator(`[id^="${id}__"]`);

    await otherItem.dragTo(archivedItem);
    await archivedItem.dragTo(otherItem);
    await archivedItem.dragTo(activeGroup);
    expect(writes).toEqual([]);

    // The same gesture between two groups that take work items does send a change.
    await otherItem.dragTo(activeGroup);
    await expect.poll(() => writes.length).toBeGreaterThan(0);
  });
}
