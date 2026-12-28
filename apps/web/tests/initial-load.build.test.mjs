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

import { builtApp } from "../../../scripts/bundle/initial-load.mjs";

const web = builtApp("web");

test("the web app still ships the Markdown parser", () => {
  assert.ok(web.ships("markdownParser"));
});

for (const route of ["(home)/page", "(all)/accounts/forgot-password/page", "(all)/accounts/reset-password/page"]) {
  test(`${route} does not load the Markdown parser first`, () => {
    assert.deepEqual(web.librariesInInitialLoad(route, ["editor", "markdownParser"]), []);
  });
}
