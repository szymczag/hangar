/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { ALL_ISSUES, getDefaultSubIssueVisibility, isHierarchyGrouping } from "@plane/constants";
import type { TIssue } from "@plane/types";
import { EIssueLayoutTypes } from "@plane/types";
import {
  getFilledGroupIds,
  getResponseGroupIds,
  getUnlistedGroupIds,
  orderWorkItemGroups,
} from "./work-item-hierarchy-groups";

describe("getResponseGroupIds", () => {
  it("returns group ids of a grouped response", () => {
    expect(getResponseGroupIds({ "epic-1": ["a"], None: ["b"] })).toEqual(["epic-1", "None"]);
  });

  it("returns the union of sub-group ids across groups", () => {
    const grouped = { "state-1": { "epic-1": ["a"], None: [] }, "state-2": { "epic-2": ["b"], None: ["c"] } };

    expect(new Set(getResponseGroupIds(grouped, "sub_group"))).toEqual(new Set(["None", "epic-1", "epic-2"]));
  });

  it("has no sub-groups in a flat response", () => {
    expect(getResponseGroupIds({ "epic-1": ["a"] }, "sub_group")).toEqual([]);
    expect(getResponseGroupIds(undefined)).toEqual([]);
  });
});

describe("getFilledGroupIds", () => {
  const board = { "state-1": { "module-1": ["a"], None: [] }, "state-2": {}, "state-3": { "module-2": ["b"] } };

  it("leaves out groups without work items, at either level", () => {
    expect(getFilledGroupIds({ "cycle-1": ["a"], "cycle-2": [], None: ["b"] })).toEqual(["cycle-1", "None"]);
    expect(getFilledGroupIds(board)).toEqual(["state-1", "state-3"]);
    expect(getFilledGroupIds(board, "sub_group")).toEqual(["module-1", "module-2"]);
    expect(getFilledGroupIds({ "cycle-1": ["a"] }, "sub_group")).toEqual([]);
    expect(getFilledGroupIds(undefined)).toEqual([]);
  });

  it("finds the groups of one work item", () => {
    expect(getFilledGroupIds(board, "group", "b")).toEqual(["state-3"]);
    expect(getFilledGroupIds(board, "sub_group", "b")).toEqual(["module-2"]);
  });
});

describe("getUnlistedGroupIds", () => {
  it("names the groups the project does not list, without the none groups", () => {
    expect(getUnlistedGroupIds(["active", "archived", "None", ALL_ISSUES], [{ id: "active" }])).toEqual(["archived"]);
  });
});

describe("orderWorkItemGroups", () => {
  const workItems: Record<string, Partial<TIssue>> = {
    late: { id: "late", sequence_id: 30 },
    early: { id: "early", sequence_id: 4 },
  };

  it("orders by identifier, keeps unresolved groups last, and drops the none groups", () => {
    const ordered = orderWorkItemGroups(["late", "unknown", "None", ALL_ISSUES, "early"], (id) =>
      workItems[id] ? (workItems[id] as TIssue) : undefined
    );

    expect(ordered.map(({ workItemId }) => workItemId)).toEqual(["early", "late", "unknown"]);
  });
});

describe("isHierarchyGrouping", () => {
  it("is set by either grouping level", () => {
    expect(isHierarchyGrouping({ layout: EIssueLayoutTypes.LIST, group_by: "epic" })).toBe(true);
    expect(isHierarchyGrouping({ layout: EIssueLayoutTypes.KANBAN, group_by: "state", sub_group_by: "parent" })).toBe(
      true
    );
    expect(isHierarchyGrouping({ layout: EIssueLayoutTypes.KANBAN, group_by: "state", sub_group_by: null })).toBe(
      false
    );
    expect(isHierarchyGrouping(undefined)).toBe(false);
  });

  it("ignores groupings the current layout does not apply", () => {
    expect(isHierarchyGrouping({ layout: EIssueLayoutTypes.LIST, group_by: "state", sub_group_by: "epic" })).toBe(
      false
    );
    expect(isHierarchyGrouping({ layout: EIssueLayoutTypes.SPREADSHEET, group_by: "epic" })).toBe(false);
  });
});
describe("getDefaultSubIssueVisibility", () => {
  it("opens the list as a hierarchy", () => {
    expect(getDefaultSubIssueVisibility(EIssueLayoutTypes.LIST)).toBe(false);
  });

  it("keeps every work item in the other layouts", () => {
    expect(getDefaultSubIssueVisibility(EIssueLayoutTypes.KANBAN)).toBe(true);
    expect(getDefaultSubIssueVisibility(EIssueLayoutTypes.SPREADSHEET)).toBe(true);
    expect(getDefaultSubIssueVisibility(undefined)).toBe(true);
  });
});
