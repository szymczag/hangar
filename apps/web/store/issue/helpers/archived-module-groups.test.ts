/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { TIssue, TIssueGroupByOptions, TIssuesResponse } from "@plane/types";

// Building the whole store would import this one again before it is ready.
vi.mock("@/lib/store-context", () => ({ store: {} }));
vi.mock("@/services/issue", () => ({ IssueService: vi.fn(), IssueArchiveService: vi.fn() }));
vi.mock("@/services/module.service", () => ({ ModuleService: vi.fn() }));
vi.mock("@/services/cycle.service", () => ({ CycleService: vi.fn() }));

import { BaseIssuesStore } from "./base-issues.store";

/**
 * A work item in an archived module, after its details were opened: they leave the archived module out of
 * `module_ids`, so the store has to find the item's group by itself.
 */

class TestStore extends BaseIssuesStore {
  fetchParentStats = () => {};
  updateParentStats = () => {};
}

const issues: Record<string, TIssue> = {};

const createStore = (group_by: TIssueGroupByOptions, sub_group_by: TIssueGroupByOptions, results: object) => {
  const root = {
    moduleMap: { old: { archived_at: "2026-01-01" }, active: { archived_at: null } },
    issues: {
      getIssueById: (id: string) => issues[id],
      getIssuesByIds: (ids: string[]) => ids.map((id) => issues[id]),
    },
  };
  const filters = { issueFilters: { displayFilters: { layout: "kanban", group_by, sub_group_by, sub_issue: true } } };
  const store = new TestStore(root as never, filters as never);
  const { groupedIssues, groupedIssueCount } = store.processIssueResponse({
    results,
    total_count: 1,
  } as TIssuesResponse);
  store.updateGroupedIssueIds(groupedIssues, groupedIssueCount);
  return store;
};
const counts = (store: TestStore, ...groups: [string, string?][]) =>
  groups.map(([group, subGroup]) => store.getGroupIssueCount(group, subGroup, false) ?? 0);

beforeEach(() => {
  issues.item = {
    id: "item",
    project_id: "project",
    state_id: "todo",
    module_ids: [],
    created_at: "2026-01-01",
  } as never;
});

describe("a work item in an archived module", () => {
  const byModule = () => createStore("module", null, { old: { results: [issues.item], total_results: 1 } });

  it("stays there and does not count under None when it gets another module", () => {
    const store = byModule();
    store.updateIssueList({ ...issues.item, module_ids: ["active"] }, issues.item);
    expect(store.groupedIssueIds).toMatchObject({ old: ["item"], active: ["item"] });
    expect(counts(store, ["old"], ["active"], ["None"])).toEqual([1, 1, 0]);
  });

  it("leaves the column when it is deleted", () => {
    const store = byModule();
    store.removeIssueFromList("item");
    expect(store.groupedIssueIds).toMatchObject({ old: [] });
    expect(counts(store, ["old"], ["None"])).toEqual([0, 0]);
  });

  it("stays in its band when its state changes", () => {
    const store = createStore("state", "module", {
      todo: { results: { old: { results: [issues.item], total_results: 1 } }, total_results: 1 },
    });
    store.updateIssueList({ ...issues.item, state_id: "done" }, issues.item);
    expect(store.groupedIssueIds).toMatchObject({ todo: { old: [] }, done: { old: ["item"] } });
    expect(counts(store, ["todo", "old"], ["done", "old"], ["done", "None"])).toEqual([0, 1, 0]);
  });

  it("leaves the column when the archived module itself is taken off", () => {
    const store = byModule();
    store.updateIssueList({ ...issues.item, module_ids: [] }, { ...issues.item, module_ids: ["old"] });
    expect(store.groupedIssueIds).toMatchObject({ old: [], None: ["item"] });
  });
});
