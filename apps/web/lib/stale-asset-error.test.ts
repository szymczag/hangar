// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, beforeEach, expect, it, vi } from "vitest";

const reload = vi.fn();

/** Fails the way a built `import()` does: Vite announces the error to the page before it rejects. */
const missingFile = async (name: string) => {
  await Promise.resolve();
  const error = new TypeError(`Failed to fetch dynamically imported module: /assets/${name}.js`);
  window.dispatchEvent(Object.assign(new Event("vite:preloadError", { cancelable: true }), { payload: error }));
  throw error;
};
const settled = () => new Promise((resolve) => setTimeout(resolve, 20));

let stopListening = () => {};
let importInPlace: typeof import("@plane/blocks/deferred-module").importInPlace;

beforeEach(async () => {
  vi.resetModules();
  sessionStorage.clear();
  reload.mockReset();
  vi.stubGlobal("location", { reload });
  ({ importInPlace } = await import("@plane/blocks/deferred-module"));
  const { recoverFromPreloadError } = await import("./stale-asset-error");
  window.addEventListener("vite:preloadError", recoverFromPreloadError);
  stopListening = () => window.removeEventListener("vite:preloadError", recoverFromPreloadError);
});

afterEach(() => {
  stopListening();
  vi.unstubAllGlobals();
});

it("does not reload for a part that handles its own missing file", async () => {
  await importInPlace(() => missingFile("activity")).catch(() => {});
  await settled();
  expect(reload).not.toHaveBeenCalled();
});

it("reloads once for any other missing file", async () => {
  await missingFile("page").catch(() => {});
  await missingFile("layout").catch(() => {});
  await settled();
  expect(reload).toHaveBeenCalledTimes(1);
});

it("tells the two apart when they fail at the same time", async () => {
  let release: (() => void) | undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  const illustration = importInPlace(() => held.then(() => missingFile("activity"))).catch(() => {});

  await missingFile("page").catch(() => {});
  await settled();
  expect(reload).toHaveBeenCalledTimes(1);

  release?.();
  await illustration;
  await settled();
  expect(reload).toHaveBeenCalledTimes(1);
});
