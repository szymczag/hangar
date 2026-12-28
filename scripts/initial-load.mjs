// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * Shared by the build tests that keep heavy code out of a page's first load
 * (apps/web/tests and apps/space/tests, FORK.md row 328): the scripts a route
 * needs before it renders, and which of them hold a given library.
 *
 * The browser fetches everything reachable over static imports from the entry,
 * the route module and its parent layouts. A dynamic `import()` is not part of
 * it, so one static import anywhere in that graph brings the library back.
 */

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { basename } from "node:path";

const ROOT = new URL("../", import.meta.url);

/** A string that survives minification and only that library contains. */
export const LIBRARIES = {
  editor: "ProseMirror-focused",
  markdownParser: "Cannot handle unknown node",
  charts: "recharts-responsive-container",
};

const STATIC_IMPORT = /(?:from|import)\s*["'`]\.\/([^"'`]+\.js)["'`]/g;

export function builtApp(app) {
  const assets = new URL(`apps/${app}/build/client/assets/`, ROOT);
  assert.ok(existsSync(assets), `apps/${app}/build/client is missing: build ${app} first`);
  const files = readdirSync(assets).filter((file) => file.endsWith(".js"));
  const sources = new Map(files.map((file) => [file, readFileSync(new URL(file, assets), "utf8")]));

  // A cached build restored over an older one leaves both in the directory, and the older one could be read.
  const manifests = files.filter((file) => file.startsWith("manifest-"));
  assert.equal(
    manifests.length,
    1,
    `apps/${app}/build must hold one route manifest, found ${manifests.length}: remove apps/${app}/build and build again`
  );
  const [manifestFile] = manifests;
  const { entry, routes } = JSON.parse(
    sources
      .get(manifestFile)
      .replace(/^window\.__reactRouterManifest=/, "")
      .replace(/;\s*$/, "")
  );

  const scriptsOf = ({ module, imports = [] }) => [module, ...imports].map((path) => basename(path));

  /** The scripts the route loads before it renders. */
  function initialScripts(routeId) {
    assert.ok(routes[routeId], `the ${app} build has no route ${routeId}`);
    const queue = scriptsOf(entry);
    for (let route = routes[routeId]; route; route = routes[route.parentId]) queue.push(...scriptsOf(route));
    const loaded = new Set();
    while (queue.length > 0) {
      const file = queue.pop();
      if (loaded.has(file)) continue;
      loaded.add(file);
      for (const [, imported] of sources.get(file).matchAll(STATIC_IMPORT)) queue.push(imported);
    }
    return [...loaded];
  }

  /** The names of the libraries that are in the route's first load. */
  function librariesInInitialLoad(routeId, libraries) {
    const scripts = initialScripts(routeId).map((file) => sources.get(file));
    return libraries.filter((name) => scripts.some((source) => source.includes(LIBRARIES[name])));
  }

  /** Whether the app ships the library at all, so that a renamed marker does not pass as an absent library. */
  const ships = (name) => [...sources.values()].some((source) => source.includes(LIBRARIES[name]));

  return { librariesInInitialLoad, ships };
}
