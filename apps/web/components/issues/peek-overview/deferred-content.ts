/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { deferModule } from "@plane/blocks/deferred-module";

/** The parts of the peek that show the editor (description, comments), loaded with the first peek (FORK.md row 328). */
export const deferredPeekContent = deferModule(() => import("./content"));
