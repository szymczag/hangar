/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Page } from "@playwright/test";

/**
 * Serve every seeded trainer's calendar as readable.
 *
 * Nothing in this stack talks to Google, so every trainer reads back
 * `not_connected`, and the planner offers no times for a calendar it cannot
 * read. Only that verdict is patched, on the real response: the trainers, their
 * booking hours and the maths over them stay the seeded round trip.
 */
export async function withReadableCalendars(page: Page): Promise<void> {
  await page.route(
    (url) => url.pathname.endsWith("/capacity/"),
    async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      for (const trainer of body.trainers ?? []) trainer.availability_status = "fresh";
      await route.fulfill({ response, json: body });
    }
  );
}
