// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { GroupByColumnTypes, TGroupedIssues, TSubGroupedIssues } from "@plane/types";
import { getFilledGroupIds, getResponseGroupIds } from "@/helpers/work-item-hierarchy-groups";

/** The columns of a list or board grouped by cycle or module, when some of the groups are archived. */

type Group = { id: string; name: string; archived?: boolean };

const state = vi.hoisted(() => ({ active: null as Group[] | null, loaded: [] as Group[] }));

vi.mock("@/lib/store-context", () => {
  const getName = (id: string) => state.loaded.find((group) => group.id === id)?.name;
  return {
    store: {
      projectRoot: { project: { currentProjectDetails: { id: "project" } } },
      cycle: { getProjectCycleDetails: () => state.active, getCycleNameById: getName },
      module: { getProjectModuleDetails: () => state.active, getModuleNameById: getName },
    },
  };
});

import { getGroupByColumns } from "./utils";

const columns = (
  groupBy: GroupByColumnTypes,
  answer: TGroupedIssues | TSubGroupedIssues,
  level: "group" | "sub_group" = "group"
) =>
  getGroupByColumns({
    groupBy,
    includeNone: true,
    isWorkspaceLevel: false,
    groupIds: getResponseGroupIds(answer, level),
    filledGroupIds: getFilledGroupIds(answer, level),
    t: (key) => key,
  }) ?? [];
const names = (...args: Parameters<typeof columns>) => columns(...args).map(({ name }) => name);

beforeEach(() => {
  state.active = [{ id: "active", name: "Active" }];
  state.loaded = [
    { id: "active", name: "Active" },
    { id: "old-b", name: "Old B" },
    { id: "old-a", name: "Old A" },
    { id: "old-empty", name: "Old and empty" },
  ];
});

describe.each(["cycle", "module"] as const)("columns by %s", (groupBy) => {
  it("have one for each archived group with work items, between the active ones and None", () => {
    expect(
      names(groupBy, { "old-b": ["1"], "old-a": ["1", "2"], active: ["3"], "old-empty": [], None: ["4"] })
    ).toEqual(["Active", "Old A", "Old B", "None"]);
  });

  it("have them as sub-groups too", () => {
    const answer = { urgent: { "old-a": ["1"], None: ["2"] }, high: { active: ["3"], "old-empty": [] } };
    expect(names(groupBy, answer, "sub_group")).toEqual(["Active", "Old A", "None"]);
  });

  it("mark the archived ones and take nothing into them", () => {
    const [active, archived] = columns(groupBy, { "old-a": ["1"] });
    expect(active.isArchived).toBeFalsy();
    expect(active.isDropDisabled).toBeFalsy();
    expect(archived).toMatchObject({
      isArchived: true,
      isDropDisabled: true,
      dropErrorMessage: `issue.archived_group.${groupBy}_drop_error`,
      payload: {},
    });
  });

  it("name the kind of group while its name is not known", () => {
    state.loaded = [];
    expect(names(groupBy, { "old-a": ["1"] })).toEqual(["Active", `common.${groupBy}`, "None"]);
  });

  it("call nothing archived before the active ones have loaded", () => {
    state.active = null;
    expect(names(groupBy, { active: ["1"] })).toEqual(["None"]);
  });
});
