/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/** The most sub-work items one copy may include; the server refuses more. */
export const MAX_COPIED_SUB_ITEMS = 100;

type TCopySource = { issueId: string | undefined; projectId: string | null | undefined; count: number };

/** Whether a new work item in `projectId` can start with the source's sub-work items at all. */
export const offersSubItemsCopy = (source: TCopySource, projectId: string | null | undefined): boolean =>
  !!source.issueId && source.count > 0 && source.projectId === projectId;

/** The part of the create body that asks the server to copy them, or nothing. */
export const subItemsCopyPayload = (
  source: TCopySource,
  projectId: string | null | undefined,
  isEnabled: boolean
): { copy_sub_items_from?: string } =>
  isEnabled && source.count <= MAX_COPIED_SUB_ITEMS && offersSubItemsCopy(source, projectId)
    ? { copy_sub_items_from: source.issueId }
    : {};
