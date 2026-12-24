/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Locator, Page } from "@playwright/test";
import { withReadableCalendars } from "../src/capacity.js";
import { capture, settled } from "../src/capture.js";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * The Workshop planner's other states, and the Workshop surfaces outside it.
 *
 * `capacity.spec.ts` photographs the planner as it opens and its schedule
 * dialog. These are the states a coordinator reaches from there: the saved
 * plans, a plan holding time, the questions asked before a plan is switched or
 * deleted, and what the page says when there is nothing or nobody to plan
 * with. The seed gives the admin two saved plans (one attached to the seeded
 * Workshop); everything else is read from the seeded stack, and the few
 * responses a story needs in another shape are patched in the browser. Every
 * dialog is photographed open and left unanswered, so nothing is written.
 */

/** The planner, waited on until its slot cards render. */
async function openPlanner(page: Page) {
  const main = page.getByRole("main").last();
  await withReadableCalendars(page);
  await page.goto(`/${fixtures().workspace.slug}/capacity/planner`);
  await expect(main.getByRole("button", { name: /Reserve for 72 hours/i }).first()).toBeVisible();
  return main;
}

/** Open the saved plans and pick one by its seeded title. */
async function choosePlan(main: Locator, title: string) {
  await main.getByRole("button", { name: "Saved plans", exact: true }).click();
  await main.getByRole("list", { name: "Saved plans" }).getByRole("button").filter({ hasText: title }).first().click();
}

test("the planner's saved plans", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  const main = await openPlanner(page);

  await main.getByRole("button", { name: "Saved plans", exact: true }).click();
  const list = main.getByRole("list", { name: "Saved plans" });
  // Both seeded plans, so the shot cannot be of the "No saved plans yet." line.
  await Promise.all(seed.plans.map((plan) => expect(list.getByText(plan.title, { exact: false })).toBeVisible()));
  await page.mouse.move(0, 0);

  await capture(page, "workshop-planner-saved-plans", {
    ready: list.getByText(seed.plans[1].title, { exact: false }),
    target: main.locator("header").first(),
  });
});

/**
 * A plan holding time.
 *
 * A hold is live only until its expiry, which the server checks against its
 * own clock, not the browser's frozen one -- so a seeded hold would be gone by
 * the time anybody ran this. The attached plan's row is served with one added,
 * three days long from the browser's clock, the way the server writes it.
 */
test("a plan holding time", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  const [held] = seed.plans;
  const clock = new Date(seed.clock).getTime();

  await page.route(
    (url) => url.pathname.endsWith("/capacity/plans/"),
    async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      for (const plan of body.results ?? []) {
        if (plan.id !== held.id) continue;
        plan.hold = {
          id: "40000000-0000-4000-8000-000000000001",
          trainer_id: seed.users.light.id,
          trainer_name: seed.trainers[0],
          workshop_starts_at: "2026-01-20T09:00:00Z",
          workshop_ends_at: "2026-01-20T13:00:00Z",
          // The seeded plan's 30 minutes of preparation, 60 of travel before and 45 after.
          blocked_starts_at: "2026-01-20T07:30:00Z",
          blocked_ends_at: "2026-01-20T13:45:00Z",
          expires_at: new Date(clock + 72 * 3_600_000).toISOString(),
          status: "active",
        };
      }
      await route.fulfill({ response, json: body });
    }
  );

  const main = await openPlanner(page);
  await choosePlan(main, held.title);
  await page.mouse.move(0, 0);

  const banner = main.getByRole("heading", { name: `Time held for ${seed.trainers[0]}` });
  await expect(main.getByRole("button", { name: "Release reservation" })).toBeVisible();

  await capture(page, "workshop-planner-hold", { ready: banner, target: main });
});

test("switching plans with unsaved changes", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  const main = await openPlanner(page);

  // An edit in the browser only: the plan is not saved.
  await main.getByRole("spinbutton", { name: /Workshop duration/ }).fill("120");
  await expect(main.getByRole("status").filter({ hasText: /^Unsaved changes$/ })).toBeVisible();
  await choosePlan(main, seed.plans[0].title);

  const title = "Save changes before switching plans?";
  const dialog = page.getByRole("dialog", { name: title });
  await settled(dialog);
  await page.mouse.move(0, 0);

  await capture(page, "workshop-planner-switch", { ready: dialog.getByText(title, { exact: true }), target: dialog });
});

test("deleting a saved plan", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  const main = await openPlanner(page);
  const plan = seed.plans[1];

  await choosePlan(main, plan.title);
  await expect(main.getByRole("status").filter({ hasText: /^All changes saved$/ })).toBeVisible();
  await main.getByRole("button", { name: "Delete plan", exact: true }).click();

  // A confirmation, so the blocks dialog is an `alertdialog`, named by its title.
  const title = `Delete “${plan.title}”?`;
  const dialog = page.getByRole("alertdialog", { name: title });
  await settled(dialog);
  await page.mouse.move(0, 0);

  await capture(page, "workshop-planner-delete", { ready: dialog.getByText(title, { exact: true }), target: dialog });
});

test("the planner with no trainers", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  const main = page.getByRole("main").last();

  // The workspace's trainers, as if nobody had opted in yet. The seed cannot
  // have it both ways: the other planner stories need its two trainers.
  await page.route(
    (url) => url.pathname.endsWith("/capacity/"),
    async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), trainers: [] } });
    }
  );
  await page.goto(`/${seed.workspace.slug}/capacity/planner`);

  const empty = main.getByRole("heading", { name: "No trainers to plan around yet." });
  await expect(empty).toBeVisible();

  await capture(page, "workshop-planner-empty", { ready: empty, target: main });
});

test("the planner when availability cannot be loaded", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  const main = page.getByRole("main").last();

  // Every read of the week fails, retries included, so the page stays on its error.
  await page.route(
    (url) => url.pathname.endsWith("/capacity/"),
    (route) => route.fulfill({ status: 503, json: { error: "Availability is temporarily unavailable." } })
  );
  await page.goto(`/${seed.workspace.slug}/capacity/planner`);

  const alert = main.getByRole("alert").filter({ hasText: "Availability could not be loaded" });
  await expect(alert.getByText("Availability is temporarily unavailable.")).toBeVisible();
  await expect(alert.getByRole("button", { name: "Retry" })).toBeVisible();

  await capture(page, "workshop-planner-error", { ready: alert, target: main });
});

/**
 * The work item's "Remove all" confirmation.
 *
 * Removing a schedule withdraws calendar invitations, which is why it asks
 * first. The dialog is photographed and left open.
 */
test("removing every session of a workshop", async ({ asUser }) => {
  const page = await asUser("light");
  const seed = fixtures();

  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues/${seed.workshop.id}`);
  const sessions = page.locator("#workshop-sessions");
  await expect(sessions.getByText(/Session 3 of 3/)).toBeVisible();
  await sessions.getByRole("button", { name: "Remove all", exact: true }).click();

  const title = "Remove every session?";
  const dialog = page.getByRole("alertdialog", { name: title });
  await settled(dialog);
  // The page shows through the backdrop at the dialog's rounded corners, and
  // where the work item's sections had landed when the button was clicked
  // varied: one run in a few recorded 46 different pixels there. With the
  // session editor at the top of the screen, the corners lie over it, and it
  // holds still (its own story is stable).
  await sessions.evaluate((element) => element.scrollIntoView({ block: "start" }));
  await page.mouse.move(0, 0);

  await capture(page, "workshop-sessions-remove-all", {
    ready: dialog.getByText(title, { exact: true }),
    target: dialog,
  });
});

/**
 * The Workshop row in the work item's properties.
 *
 * Only the row, not the panel: the panel's right edge gains a scrollbar on
 * some runs (see work-item-types.spec.ts), and the row is what this story is
 * about -- the session count and the span the three seeded sessions cover,
 * wrapped onto a second line rather than cut off.
 */
test("the workshop summary in the properties", async ({ asUser }) => {
  const page = await asUser("light");
  const seed = fixtures();

  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues/${seed.workshop.id}`);
  const summary = page.getByRole("button", { name: /^3 sessions · / });
  await expect(summary).toBeVisible();
  // The summary wraps at 1440px; an ellipsis once hid the span's end date.
  expect(await summary.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);

  await capture(page, "workshop-schedule-property", { ready: summary, target: summary.locator("xpath=../..") });
});

/**
 * The project's Workshops card in the work item types settings.
 *
 * The seeded project holds the seeded Workshop, so the card explains why the
 * type cannot be turned off and the button is disabled.
 */
test("the project's Workshops card", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  const main = page.getByRole("main").last();

  await page.goto(`/${seed.workspace.slug}/settings/projects/${seed.project.id}/work-item-types`);
  const status = main.getByText("Workshops are enabled", { exact: true });
  await expect(status).toBeVisible();
  await expect(main.getByText(/This project holds 1 Workshop,/)).toBeVisible();
  await expect(main.getByRole("button", { name: "Turn off", exact: true })).toBeDisabled();

  await capture(page, "workshops-card", { ready: status, target: status.locator("xpath=../..") });
});
