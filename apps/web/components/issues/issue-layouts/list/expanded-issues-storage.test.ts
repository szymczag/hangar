/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getExpandedBlockKey, isIssueBlockExpanded, persistIssueBlockExpandedState } from "./expanded-issues-storage";

// The list layout keeps the rows whose sub-work items are expanded in local storage, so they stay expanded after a
// refresh.

const STORAGE_KEY = "list_layout_expanded_issue_blocks";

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
    expect(isIssueBlockExpanded(key)).toBe(false);

    persistIssueBlockExpandedState(key, true);
    expect(isIssueBlockExpanded(key)).toBe(true);
    expect(isIssueBlockExpanded(getExpandedBlockKey("item", "other-group", 0))).toBe(false);

    persistIssueBlockExpandedState(key, false);
    expect(isIssueBlockExpanded(key)).toBe(false);
  });

  it("stores a row once however often it is expanded", () => {
    const key = getExpandedBlockKey("item", "group", 0);
    persistIssueBlockExpandedState(key, true);
    persistIssueBlockExpandedState(key, true);
    expect(JSON.parse(store.get(STORAGE_KEY) ?? "[]")).toEqual([key]);
  });

  it("keeps only the 100 most recently expanded rows", () => {
    for (let index = 0; index < 105; index += 1) {
      persistIssueBlockExpandedState(getExpandedBlockKey(`item-${index}`, "group", 0), true);
    }
    const stored = JSON.parse(store.get(STORAGE_KEY) ?? "[]") as string[];
    expect(stored).toHaveLength(100);
    expect(isIssueBlockExpanded(getExpandedBlockKey("item-4", "group", 0))).toBe(false);
    expect(isIssueBlockExpanded(getExpandedBlockKey("item-5", "group", 0))).toBe(true);
    expect(isIssueBlockExpanded(getExpandedBlockKey("item-104", "group", 0))).toBe(true);
  });

  it("treats a stored value that is not a list as nothing expanded", () => {
    store.set(STORAGE_KEY, JSON.stringify({ unexpected: true }));
    expect(isIssueBlockExpanded(getExpandedBlockKey("item", "group", 0))).toBe(false);
  });

  it("treats unavailable local storage as nothing expanded", () => {
    vi.stubGlobal("window", {
      get localStorage(): Storage {
        throw new DOMException("blocked", "SecurityError");
      },
    });
    expect(isIssueBlockExpanded(getExpandedBlockKey("item", "group", 0))).toBe(false);
    expect(() => persistIssueBlockExpandedState(getExpandedBlockKey("item", "group", 0), true)).not.toThrow();
  });
});
