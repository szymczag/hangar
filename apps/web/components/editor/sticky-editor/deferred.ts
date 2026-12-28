/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { deferModule } from "@plane/blocks/deferred-module";

/** The stickies' editor, loaded with the first sticky on screen (FORK.md row 328). */
export const deferredStickyEditor = deferModule(() => import("./editor"));
