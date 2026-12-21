/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { getValueFromLocalStorage, setValueIntoLocalStorage } from "@plane/hooks";
import { getIssueBlockId } from "../utils";

// keys of the list rows whose sub-work items are expanded in the list layout, one list per user and workspace, so
// people sharing a browser do not see each other's rows
const EXPANDED_BLOCKS_STORAGE_PREFIX = "list_layout_expanded_issue_blocks";
// the earlier key held one list for everyone on the browser: it is never read, and removed once per page load
const LEGACY_EXPANDED_BLOCKS_STORAGE_KEY = EXPANDED_BLOCKS_STORAGE_PREFIX;
// keeps the stored value bounded; the least recently expanded rows are dropped first
const MAX_PERSISTED_BLOCKS = 100;

let isLegacyKeyRemoved = false;

const removeLegacyKey = () => {
  if (isLegacyKeyRemoved) return;
  isLegacyKeyRemoved = true;
  try {
    window.localStorage.removeItem(LEGACY_EXPANDED_BLOCKS_STORAGE_KEY);
  } catch {
    // local storage can be unavailable (blocked site data, private mode): there is nothing to remove
  }
};

/** The storage key for one user in one workspace; `undefined` until both are known, and then nothing is stored. */
export const getExpandedBlocksStorageKey = (userId: string | undefined, workspaceSlug: string | undefined) =>
  userId && workspaceSlug ? `${EXPANDED_BLOCKS_STORAGE_PREFIX}:${userId}:${workspaceSlug}` : undefined;

// one key per row: a work item can be listed under several groups, and both on its own and nested under its parent
export const getExpandedBlockKey = (issueId: string, groupId: string, nestingLevel: number) =>
  `${getIssueBlockId(issueId, groupId)}_${nestingLevel}`;

// read on every call instead of cached, so rows opened from another tab are picked up
const readExpandedBlockKeys = (storageKey: string): string[] => {
  removeLegacyKey();
  try {
    const keys = getValueFromLocalStorage(storageKey, []);
    return Array.isArray(keys) ? keys : [];
  } catch {
    // local storage can be unavailable (blocked site data, private mode): behave as if nothing was persisted
    return [];
  }
};

export const isIssueBlockExpanded = (storageKey: string | undefined, blockKey: string): boolean =>
  !!storageKey && readExpandedBlockKeys(storageKey).includes(blockKey);

export const persistIssueBlockExpandedState = (
  storageKey: string | undefined,
  blockKey: string,
  isExpanded: boolean
) => {
  if (!storageKey) return;
  const keys = readExpandedBlockKeys(storageKey).filter((key) => key !== blockKey);
  if (isExpanded) keys.push(blockKey);
  setValueIntoLocalStorage(storageKey, keys.slice(-MAX_PERSISTED_BLOCKS));
};
