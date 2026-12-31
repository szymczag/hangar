/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { TIssue, TIssueGroupByOptions, TIssuesResponse } from "@plane/types";

const { patchIssue, createIssue, deleteIssue, archiveIssue, addModulesToIssue, addIssueToCycle } = vi.hoisted(() => ({
  addModulesToIssue: vi.fn(),
  addIssueToCycle: vi.fn(),
  patchIssue: vi.fn(),
  createIssue: vi.fn(),
  deleteIssue: vi.fn(),
  archiveIssue: vi.fn(),
}));

// Building the whole store would import this one again before it is ready.
vi.mock("@/lib/store-context", () => ({ store: {} }));
vi.mock("@/services/issue", () => ({
  IssueService: class {
    patchIssue = patchIssue;
    createIssue = createIssue;
    deleteIssue = deleteIssue;
    addIssueToCycle = addIssueToCycle;
  },
  IssueArchiveService: class {
    archiveIssue = archiveIssue;
  },
}));
vi.mock("@/services/module.service", () => ({
  ModuleService: class {
    addModulesToIssue = addModulesToIssue;
  },
}));
vi.mock("@/services/cycle.service", () => ({ CycleService: vi.fn() }));

import { ALL_ISSUES } from "@plane/constants";
import { BaseIssuesStore } from "./base-issues.store";
import { getGroupKey } from "./base-issues-utils";

/**
 * The server counts a work item once in the total and once in every group and sub-group it is in. After a change the
 * store has to show the counts a reload would show.
 */

class TestStore extends BaseIssuesStore {
  fetchParentStats = () => {};
  updateParentStats = () => {};
}

type Grouping = TIssueGroupByOptions;
const PROPERTY = { module: "module_ids", labels: "label_ids", assignees: "assignee_ids", state: "state_id" } as const;

let issues: Record<string, TIssue> = {};

const groupsOf = (issue: TIssue, grouping: Grouping): string[] => {
  const value = issue[PROPERTY[grouping as keyof typeof PROPERTY]];
  if (Array.isArray(value)) return value.length > 0 ? value : ["None"];
  return [value ?? "None"];
};

/** The answer of the server, with at most `perGroup` work items loaded in every group. */
const serverResponse = (groupBy: Grouping, subGroupBy: Grouping, perGroup: number) => {
  const page = (items: TIssue[]) => ({ results: items.slice(0, perGroup), total_results: items.length });
  const split = (items: TIssue[], grouping: Grouping, answer: (items: TIssue[]) => object) =>
    Object.fromEntries(
      [...new Set(items.flatMap((issue) => groupsOf(issue, grouping)))].map((group) => [
        group,
        answer(items.filter((issue) => groupsOf(issue, grouping).includes(group))),
      ])
    );
  const all = Object.values(issues);
  const results = !groupBy
    ? all.slice(0, perGroup)
    : split(all, groupBy, (items) =>
        subGroupBy ? { ...page(items), results: split(items, subGroupBy, page) } : page(items)
      );
  return { results, total_count: all.length } as TIssuesResponse;
};

const load = (
  groupBy: Grouping,
  subGroupBy: Grouping = null,
  { perGroup = 50, layout = "kanban", sub_issue = true, page = {} } = {}
) => {
  const root = {
    ...page,
    moduleMap: { m1: { archived_at: null }, m2: { archived_at: null }, m3: { archived_at: null } },
    issues: {
      issuesMap: issues,
      getIssueById: (id: string) => issues[id],
      getIssuesByIds: (ids: string[]) => ids.map((id) => issues[id]),
      addIssue: (added: TIssue[]) => added.forEach((issue) => (issues[issue.id] = issue)),
      updateIssue: (id: string, data: Partial<TIssue>) => (issues[id] = { ...issues[id], ...data }),
      removeIssue: (id: string) => delete issues[id],
    },
  };
  const displayFilters = { layout, group_by: groupBy, sub_group_by: subGroupBy, sub_issue };
  const store = new TestStore(root as never, { issueFilters: { displayFilters } } as never);
  const { groupedIssues, groupedIssueCount } = store.processIssueResponse(
    serverResponse(groupBy, subGroupBy, perGroup)
  );
  store.updateGroupedIssueIds(groupedIssues, groupedIssueCount);
  return store;
};

/** Every count that is not zero: a group that became empty stays in the store until a reload. */
const counts = (store: TestStore) =>
  Object.fromEntries(Object.entries(store.groupedIssueCount).filter(([, count]) => count !== 0));

const issue = (id: string, data: Partial<TIssue> = {}) =>
  ({
    id,
    project_id: "project",
    state_id: "todo",
    module_ids: [],
    label_ids: [],
    assignee_ids: [],
    created_at: "2026-01-01",
    ...data,
  }) as TIssue;

const update = (store: TestStore, data: Partial<TIssue>) => store.issueUpdate("workspace", "project", "item", data);

beforeEach(() => {
  vi.resetAllMocks();
  issues = {
    item: issue("item"),
    other: issue("other", { module_ids: ["m1", "m2"], label_ids: ["m1"], assignee_ids: ["m2"] }),
    none: issue("none", { state_id: "done" }),
  };
});

/** From, to: values of a property that holds several. */
const CHANGES: [string, string[], string[]][] = [
  ["gets a second value", ["m1"], ["m1", "m2"]],
  ["gets two more values", ["m1"], ["m1", "m2", "m3"]],
  ["loses one of two values", ["m1", "m2"], ["m1"]],
  ["loses two of three values", ["m1", "m2", "m3"], ["m2"]],
  ["swaps one of two values", ["m1", "m2"], ["m2", "m3"]],
  ["swaps two values for one", ["m1", "m2"], ["m3"]],
  ["gets its first value", [], ["m1"]],
  ["gets its first two values", [], ["m1", "m2"]],
  ["loses its last value", ["m1"], []],
  ["loses its last two values", ["m1", "m2"], []],
];

/** The groupings of a list or board, with the property that changes in them. */
const VIEWS: [Grouping, Grouping, "module_ids" | "label_ids" | "assignee_ids"][] = [
  ["module", null, "module_ids"],
  ["labels", null, "label_ids"],
  ["assignees", null, "assignee_ids"],
  ["state", "module", "module_ids"],
  ["module", "state", "module_ids"],
  ["labels", "module", "module_ids"],
];

describe.each(VIEWS)("grouped by %s and %s", (groupBy, subGroupBy, property) => {
  it.each(CHANGES)("counts a work item once when it %s", async (_name, from, to) => {
    issues.item = issue("item", { label_ids: ["m1", "m2"], [property]: from });
    const store = load(groupBy, subGroupBy);
    await update(store, { [property]: to });
    expect(counts(store)).toEqual(counts(load(groupBy, subGroupBy)));
  });

  it.each(CHANGES)("restores the counts when the server refuses that it %s", async (_name, from, to) => {
    issues.item = issue("item", { label_ids: ["m1", "m2"], [property]: from });
    const store = load(groupBy, subGroupBy);
    const before = counts(store);
    patchIssue.mockRejectedValue(new Error("refused"));
    await expect(update(store, { [property]: to })).rejects.toThrow("refused");
    expect(counts(store)).toEqual(before);
  });

  it("counts a work item that is created, deleted or archived", async () => {
    const values = { module_ids: ["m1", "m2"], label_ids: ["m1", "m2"], assignee_ids: ["m1", "m2"] };
    issues.item = issue("item", values);
    issues.archived = issue("archived", values);
    const store = load(groupBy, subGroupBy);

    createIssue.mockResolvedValue(issue("created", values));
    await store.createIssue("workspace", "project", {});
    expect(counts(store)).toEqual(counts(load(groupBy, subGroupBy)));

    await store.removeIssue("workspace", "project", "item");
    expect(counts(store)).toEqual(counts(load(groupBy, subGroupBy)));

    archiveIssue.mockResolvedValue({ archived_at: "2026-02-01" });
    await store.issueArchive("workspace", "project", "archived");
    delete issues.archived;
    expect(counts(store)).toEqual(counts(load(groupBy, subGroupBy)));
  });
});

describe("a state change", () => {
  it.each<[Grouping, Grouping]>([
    ["state", null],
    ["state", "module"],
    ["module", "state"],
    ["module", "labels"],
    ["module", null],
    [null, null],
  ])("keeps the total, grouped by %s and %s", async (groupBy, subGroupBy) => {
    issues.item = issue("item", { module_ids: ["m1", "m2"], label_ids: ["m1", "m2"] });
    const store = load(groupBy, subGroupBy);
    await update(store, { state_id: "done" });
    expect(counts(store)).toEqual(counts(load(groupBy, subGroupBy)));
    expect(store.getGroupIssueCount(undefined, undefined, false)).toBe(3);
  });

  it("counts right when the modules change at the same time", async () => {
    issues.item = issue("item", { module_ids: ["m1", "m2"] });
    const store = load("state", "module");
    await update(store, { state_id: "done", module_ids: ["m2", "m3"] });
    expect(counts(store)).toEqual(counts(load("state", "module")));
  });
});

it("counts right when only a part of every group is loaded", async () => {
  issues.item = issue("item", { module_ids: ["m1"] });
  for (let i = 0; i < 5; i++) issues[`more-${i}`] = issue(`more-${i}`, { module_ids: ["m1", "m2"] });
  const store = load("state", "module", { perGroup: 1 });
  await update(store, { module_ids: ["m1", "m2"] });
  expect(counts(store)).toEqual(counts(load("state", "module", { perGroup: 1 })));
  await update(store, { state_id: "done" });
  expect(counts(store)).toEqual(counts(load("state", "module", { perGroup: 1 })));
});

it("adds and removes a work item in a list without groups", () => {
  const store = load(null, null, { layout: "list" });
  store.removeIssueFromList("item");
  expect(store.groupedIssueCount).toEqual({ [ALL_ISSUES]: 2 });
  store.addIssueToList("item");
  expect(store.groupedIssueCount).toEqual({ [ALL_ISSUES]: 3 });
});

it("changes only the group and the sub-group a work item joins", async () => {
  issues = { item: issue("item", { module_ids: ["m1"] }) };
  const store = load("state", "module");
  await update(store, { module_ids: ["m1", "m2"] });
  expect(counts(store)).toEqual({
    [ALL_ISSUES]: 1,
    todo: 1,
    [getGroupKey("todo", "m1")]: 1,
    [getGroupKey("todo", "m2")]: 1,
  });
});

/** The page of a module or a cycle shows only its own work items: leaving it takes the work item off every list. */
describe("on the page of", () => {
  const onPage = (page: object) => {
    issues.item = issue("item", { module_ids: ["m1", "m2"], label_ids: ["m1", "m2"], cycle_id: "c1" });
    return load("labels", "assignees", { page });
  };

  it.each([
    ["another module is added", ["m3"], [], 3],
    ["another module is removed", [], ["m2"], 3],
    ["this module is removed", [], ["m1"], 2],
  ])("a module: %s", async (_name, added, removed, total) => {
    const store = onPage({ moduleId: "m1" });
    const before = counts(store);
    await store.changeModulesInIssue("workspace", "project", "item", added, removed);
    if (total === 2) delete issues.item;
    expect(counts(store)).toEqual(total === 3 ? before : counts(load("labels", "assignees")));
  });

  it("a module: the server refuses to remove this module", async () => {
    const store = onPage({ moduleId: "m1" });
    const before = counts(store);
    addModulesToIssue.mockRejectedValue(new Error("refused"));
    await expect(store.changeModulesInIssue("workspace", "project", "item", [], ["m1"])).rejects.toThrow("refused");
    expect(counts(store)).toEqual(before);
  });

  it("a cycle: the work item moves to another cycle", async () => {
    const store = onPage({ cycleId: "c1" });
    await store.addCycleToIssue("workspace", "project", "c2", "item");
    delete issues.item;
    expect(counts(store)).toEqual(counts(load("labels", "assignees")));
  });
});

it("does not count a hidden sub-item that gets another label", async () => {
  const store = load("labels", null, { sub_issue: false });
  const before = counts(store);
  issues.item = issue("item", { parent_id: "other", label_ids: ["m1"] });
  await update(store, { label_ids: ["m1", "m2"] });
  expect(counts(store)).toEqual(before);
});
