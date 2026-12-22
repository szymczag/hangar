/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { devices } from "@playwright/test";
import { withReadableCalendars } from "../src/capacity.js";
import { capture } from "../src/capture.js";
import { expect, fixtures, test } from "../src/fixtures.js";

/**
 * The Workshop planner and the work item's session editor on a phone.
 *
 * Captured full-viewport, like `mobile-layout.spec.ts`: each story is about what
 * fits across 375 pixels. The planner lays its form, trainers and slot cards
 * out for a wide window, and the session editor holds date and time inputs the
 * browser will not shrink.
 */

// A phone, not a narrow desktop window; see mobile-layout.spec.ts. The viewport
// and the scale are re-asserted after the spread.
test.use({ ...devices["Pixel 5"], viewport: { width: 375, height: 812 }, deviceScaleFactor: 1 });

test("the workshop planner on a phone", async ({ asUser }) => {
  const page = await asUser("admin");
  const seed = fixtures();
  const main = page.getByRole("main").last();

  await withReadableCalendars(page);
  await page.goto(`/${seed.workspace.slug}/capacity/planner`);

  // The slot cards come last, so waiting on one waits on the whole planner.
  await expect(main.getByRole("button", { name: /Reserve for 72 hours/i }).first()).toBeVisible();

  await capture(page, "mobile-workshop-planner", {
    ready: main.getByRole("button", { name: "Saved plans", exact: true }),
  });
});

test("workshop sessions on a phone", async ({ asUser }) => {
  const page = await asUser("light");
  const seed = fixtures();

  await page.goto(`/${seed.workspace.slug}/projects/${seed.project.id}/issues/${seed.workshop.id}`);
  const sessions = page.locator("#workshop-sessions");
  const ready = sessions.getByRole("button", { name: /Save schedule/i });
  await expect(ready).toBeVisible();
  await expect(sessions.getByText(/Session 3 of 3/)).toBeVisible();

  // The editor's top at the top of the screen, so the shot shows its first session.
  await sessions.evaluate((element) => element.scrollIntoView({ block: "start" }));

  await capture(page, "mobile-workshop-sessions", { ready: sessions.getByText(/Session 1 of 3/) });
});
