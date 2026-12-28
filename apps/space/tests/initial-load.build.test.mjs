// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * A visitor of a published board gets the editor only after opening a work
 * item (FORK.md row 328). One static import of the editor from a board page,
 * or of the Markdown parser from the main entry of `@plane/utils`, puts them
 * back into the first load without any other sign.
 *
 *   pnpm turbo run build --filter=space && pnpm test:space-build
 */

import assert from "node:assert/strict";
import test from "node:test";

import { builtApp } from "../../../scripts/bundle/initial-load.mjs";

const space = builtApp("space");

test("the space app still ships the editor and the Markdown parser", () => {
  assert.ok(space.ships("editor"));
  assert.ok(space.ships("markdownParser"));
});

for (const route of ["page", "accounts/forgot-password/page", "accounts/reset-password/page", "issues/[anchor]/page"]) {
  test(`${route} does not load the editor or the Markdown parser first`, () => {
    assert.deepEqual(space.librariesInInitialLoad(route, ["editor", "markdownParser"]), []);
  });
}
