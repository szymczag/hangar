// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * Heavy libraries stay out of the first load of pages that do not show them
 * (FORK.md row 328). One static import anywhere in a page's module graph puts
 * them back without any other sign.
 *
 *   pnpm turbo run build --filter=web && pnpm test:web-build
 */

import assert from "node:assert/strict";
import test from "node:test";

import { builtApp } from "../../../scripts/initial-load.mjs";

const web = builtApp("web");

const WORKSPACE = "(all)/[workspaceSlug]";
const PROJECT = `${WORKSPACE}/(projects)/projects/(detail)/[projectId]`;

test("the web app still ships the editor, the Markdown parser and the charts", () => {
  for (const library of ["editor", "markdownParser", "charts"]) assert.ok(web.ships(library), library);
});

for (const route of [
  "(home)/page",
  "(all)/accounts/forgot-password/page",
  "(all)/accounts/reset-password/page",
  `${WORKSPACE}/(settings)/settings/(workspace)/members/page`,
  `${WORKSPACE}/(settings)/settings/projects/[projectId]/members/page`,
  `${WORKSPACE}/(projects)/page`,
  `${WORKSPACE}/(projects)/capacity/page`,
  `${WORKSPACE}/(projects)/capacity/planner/page`,
  `${WORKSPACE}/(projects)/projects/(list)/page`,
  `${WORKSPACE}/(projects)/stickies/page`,
  `${PROJECT}/issues/(list)/page`,
  `${PROJECT}/cycles/(list)/page`,
  `${PROJECT}/cycles/(detail)/[cycleId]/page`,
  `${PROJECT}/modules/(list)/page`,
  `${PROJECT}/modules/(detail)/[moduleId]/page`,
  `${PROJECT}/views/(detail)/[viewId]/page`,
]) {
  test(`${route} does not load the editor, the Markdown parser or the charts first`, () => {
    assert.deepEqual(web.librariesInInitialLoad(route, ["editor", "markdownParser", "charts"]), []);
  });
}
