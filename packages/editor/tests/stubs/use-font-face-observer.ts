/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * Stands in for `use-font-face-observer` in the DOM tests (see vitest.config.ts). happy-dom never
 * loads the Material Symbols font, so the real hook always settles on `false`; this answers
 * `false` at once and starts no fontfaceobserver load.
 */
export default function useFontFaceObserver(): boolean {
  return false;
}
