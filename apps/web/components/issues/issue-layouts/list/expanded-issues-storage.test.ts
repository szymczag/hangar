/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  getExpandedBlockKey,
  getExpandedBlocksStorageKey,
  isIssueBlockExpanded,
  persistIssueBlockExpandedState,
} from "./expanded-issues-storage";

// The list layout keeps the rows whose sub-work items are expanded in local storage, so they stay expanded after a
// refresh, one list per user and workspace.

const LEGACY_KEY = "list_layout_expanded_issue_blocks";
const STORAGE_KEY = getExpandedBlocksStorageKey("user-a", "acme")!;

let store: Map<string, string>;

const stubLocalStorage = () => {
  store = new Map();
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => void store.set(key, value),
      removeItem: (key: string) => void store.delete(key),
    },
  });
};

beforeEach(stubLocalStorage);

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("expanded list rows", () => {
  it("keys a row by work item, group and nesting level", () => {
    expect(getExpandedBlockKey("item", "group", 0)).not.toBe(getExpandedBlockKey("item", "other-group", 0));
    expect(getExpandedBlockKey("item", "group", 0)).not.toBe(getExpandedBlockKey("item", "group", 1));
  });

  it("remembers an expanded row and forgets it once collapsed", () => {
    const key = getExpandedBlockKey("item", "group", 0);
    expect(isIssueBlockExpanded(STORAGE_KEY, key)).toBe(false);

    persistIssueBlockExpandedState(STORAGE_KEY, key, true);
    expect(isIssueBlockExpanded(STORAGE_KEY, key)).toBe(true);
    expect(isIssueBlockExpanded(STORAGE_KEY, getExpandedBlockKey("item", "other-group", 0))).toBe(false);

    persistIssueBlockExpandedState(STORAGE_KEY, key, false);
    expect(isIssueBlockExpanded(STORAGE_KEY, key)).toBe(false);
  });

  it("stores a row once however often it is expanded", () => {
    const key = getExpandedBlockKey("item", "group", 0);
    persistIssueBlockExpandedState(STORAGE_KEY, key, true);
    persistIssueBlockExpandedState(STORAGE_KEY, key, true);
    expect(JSON.parse(store.get(STORAGE_KEY) ?? "[]")).toEqual([key]);
  });

  it("keeps only the 100 most recently expanded rows", () => {
    for (let index = 0; index < 105; index += 1) {
      persistIssueBlockExpandedState(STORAGE_KEY, getExpandedBlockKey(`item-${index}`, "group", 0), true);
    }
    const stored = JSON.parse(store.get(STORAGE_KEY) ?? "[]") as string[];
    expect(stored).toHaveLength(100);
    expect(isIssueBlockExpanded(STORAGE_KEY, getExpandedBlockKey("item-4", "group", 0))).toBe(false);
    expect(isIssueBlockExpanded(STORAGE_KEY, getExpandedBlockKey("item-5", "group", 0))).toBe(true);
    expect(isIssueBlockExpanded(STORAGE_KEY, getExpandedBlockKey("item-104", "group", 0))).toBe(true);
  });

  it("treats a stored value that is not a list as nothing expanded", () => {
    store.set(STORAGE_KEY, JSON.stringify({ unexpected: true }));
    expect(isIssueBlockExpanded(STORAGE_KEY, getExpandedBlockKey("item", "group", 0))).toBe(false);
  });

  it("treats unavailable local storage as nothing expanded", () => {
    vi.stubGlobal("window", {
      get localStorage(): Storage {
        throw new DOMException("blocked", "SecurityError");
      },
    });
    expect(isIssueBlockExpanded(STORAGE_KEY, getExpandedBlockKey("item", "group", 0))).toBe(false);
    expect(() =>
      persistIssueBlockExpandedState(STORAGE_KEY, getExpandedBlockKey("item", "group", 0), true)
    ).not.toThrow();
  });

  it("keeps each user's and each workspace's rows apart", () => {
    const key = getExpandedBlockKey("item", "group", 0);
    const otherUser = getExpandedBlocksStorageKey("user-b", "acme");
    const otherWorkspace = getExpandedBlocksStorageKey("user-a", "globex");
    expect(new Set([STORAGE_KEY, otherUser, otherWorkspace]).size).toBe(3);

    persistIssueBlockExpandedState(STORAGE_KEY, key, true);
    expect(isIssueBlockExpanded(otherUser, key)).toBe(false);
    expect(isIssueBlockExpanded(otherWorkspace, key)).toBe(false);

    persistIssueBlockExpandedState(otherUser, key, false);
    expect(isIssueBlockExpanded(STORAGE_KEY, key)).toBe(true);
  });

  it("stores nothing until the user and the workspace are known", () => {
    const key = getExpandedBlockKey("item", "group", 0);
    expect(getExpandedBlocksStorageKey(undefined, "acme")).toBeUndefined();
    expect(getExpandedBlocksStorageKey("user-a", undefined)).toBeUndefined();

    persistIssueBlockExpandedState(undefined, key, true);
    expect(isIssueBlockExpanded(undefined, key)).toBe(false);
    expect([...store.keys()].filter((storedKey) => storedKey !== LEGACY_KEY)).toEqual([]);
  });

  it("never reads the earlier key shared by every user, and removes it once per page load", async () => {
    // a fresh module stands for a fresh page load: the removal is not repeated on every read
    vi.resetModules();
    // the module's dependencies read the bare `localStorage` global when they load
    vi.stubGlobal("localStorage", (globalThis as unknown as { window: { localStorage: unknown } }).window.localStorage);
    const fresh = await import("./expanded-issues-storage");
    const key = getExpandedBlockKey("item", "group", 0);
    store.set(LEGACY_KEY, JSON.stringify([key]));

    expect(fresh.isIssueBlockExpanded(STORAGE_KEY, key)).toBe(false);
    expect(store.has(LEGACY_KEY)).toBe(false);

    store.set(LEGACY_KEY, JSON.stringify([key]));
    expect(fresh.isIssueBlockExpanded(STORAGE_KEY, key)).toBe(false);
    expect(store.has(LEGACY_KEY)).toBe(true);
  });
});
