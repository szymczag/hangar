/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { fileURLToPath } from "node:url";

export default {
  resolve: {
    tsconfigPaths: true,
    // The Next.js shims, aliased as in vite.config.ts.
    alias: {
      "next/link": fileURLToPath(new URL("app/compat/next/link.tsx", import.meta.url)),
      "next/navigation": fileURLToPath(new URL("app/compat/next/navigation.ts", import.meta.url)),
    },
  },
  test: {
    environment: "node",
    // i18next-icu imports the CommonJS intl-messageformat as a default, which plain Node resolves to
    // the module object: messages would then come back with their {variables} unfilled.
    server: { deps: { inline: ["i18next-icu"] } },
    // Restricted to TypeScript suites. apps/web/tests/*.test.mjs are node:test
    // contracts with no vitest suite in them, run separately by the
    // test:react-runtime-contracts script; without this vitest collects them
    // and fails on files that are not its own.
    include: ["**/*.test.ts", "**/*.test.tsx"],
    exclude: ["**/node_modules/**", "**/build/**", "**/dist/**"],
  },
};
