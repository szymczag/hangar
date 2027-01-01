/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { fileURLToPath } from "node:url";

// Separate from vite.config.ts, which loads the React Router plugin; the unit
// suites need only the `@/` alias. Restricted to TypeScript suites: the
// tests/*.build.test.mjs files are node:test checks of the built app, run by
// test:space-build after a build. The Next.js navigation shim is aliased as
// in vite.config.ts.
export default {
  resolve: {
    tsconfigPaths: true,
    alias: {
      "next/navigation": fileURLToPath(new URL("app/compat/next/navigation.ts", import.meta.url)),
    },
  },
  test: {
    environment: "node",
    // i18next-icu imports the CommonJS intl-messageformat as a default, which plain Node resolves to
    // the module object: messages would then come back with their {variables} unfilled.
    server: { deps: { inline: ["i18next-icu"] } },
    include: ["**/*.test.ts", "**/*.test.tsx"],
    exclude: ["**/node_modules/**", "**/build/**", "**/dist/**"],
  },
};
