/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { fileURLToPath } from "node:url";

// The editor source imports through the tsconfig alias (`@/...`); tests that
// load extensions need it resolved.
const resolve = { tsconfigPaths: true };

// The callout's logo and the logo picker come from @plane/blocks, whose `Logo` and material icon
// list call `use-font-face-observer` to learn when the Material Symbols font has loaded. The hook
// starts a fontfaceobserver load in an effect with no cleanup, and that load cannot be cancelled.
// happy-dom has no `document.fonts`, so the load takes fontfaceobserver's fallback path: a
// `setTimeout` loop every 50 ms that reads `document` until its 3 s timeout. Each mount leaves that
// loop running for 3 s after the editor is unmounted and destroyed, long past a test file that
// finishes in half a second. A tick that lands after happy-dom is torn down throws
// `ReferenceError: document is not defined` as an unhandled error and fails the run although
// every test passed. No DOM test is about font loading, so the hook is replaced with one that
// answers what the real one settles on here, `false`, and starts no timer.
const domResolve = {
  ...resolve,
  alias: {
    "use-font-face-observer": fileURLToPath(new URL("./tests/stubs/use-font-face-observer.ts", import.meta.url)),
  },
};

export default {
  resolve,
  test: {
    projects: [
      {
        resolve,
        test: {
          name: "node",
          environment: "node",
          // The security suites run without a DOM so they exercise the Node
          // entry of @tiptap/html; src/** holds unit tests that sit beside their
          // module (markdown-paste).
          include: ["tests/**/*.test.ts", "src/**/*.test.ts"],
          exclude: ["src/**/__tests__/**"],
        },
      },
      {
        resolve: domResolve,
        test: {
          name: "dom",
          // Upstream's editor and hook tests render into a document.
          environment: "happy-dom",
          include: ["src/**/__tests__/**/*.test.ts"],
        },
      },
    ],
  },
};
