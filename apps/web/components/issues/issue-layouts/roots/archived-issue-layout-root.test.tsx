// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, render, waitFor } from "@testing-library/react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The archive is outside the project layout that loads the project's cycles and modules, and the columns of a grouped
 * list are built from them.
 */

const state = vi.hoisted(() => ({
  groupBy: null as string | null,
  loaded: false,
  succeeds: true,
  calls: [] as string[],
}));

vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme", projectId: "project" }) }));
vi.mock("@/hooks/store/use-issues", () => ({
  useIssues: () => ({
    issuesFilter: {
      getIssueFilters: () => ({}),
      issueFilters: { displayFilters: { group_by: state.groupBy } },
      fetchFilters: async () => {},
      updateFilterExpression: () => {},
    },
  }),
}));
const request = (name: string) => async () => {
  state.calls.push(name);
  state.loaded = state.succeeds;
};
const getDetails = () => (state.loaded ? [] : null);
vi.mock("@/hooks/store/use-cycle", () => ({
  useCycle: () => ({ getProjectCycleDetails: getDetails, fetchAllCycles: request("cycles") }),
}));
vi.mock("@/hooks/store/use-module", () => ({
  useModule: () => ({ getProjectModuleDetails: getDetails, fetchModules: request("modules") }),
}));
vi.mock("@/components/work-item-filters/filters-hoc/project-level", () => ({
  ProjectLevelWorkItemFiltersHOC: () => null,
}));
vi.mock("@/components/work-item-filters/filters-row", () => ({ WorkItemFiltersRow: () => null }));
vi.mock("../../peek-overview", () => ({ IssuePeekOverview: () => null }));
vi.mock("../list/roots/archived-issue-root", () => ({ ArchivedIssueListLayout: () => null }));

import { ArchivedIssueLayoutRoot } from "./archived-issue-layout-root";

const page = () => (
  <SWRConfig value={{ dedupingInterval: 0 }}>
    <ArchivedIssueLayoutRoot />
  </SWRConfig>
);
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

beforeEach(() => {
  Object.assign(state, { groupBy: null, loaded: false, succeeds: true, calls: [] });
});
afterEach(cleanup);

describe("the archived work items", () => {
  it.each([
    ["cycle", "cycles"],
    ["module", "modules"],
  ])("load the project's list once when grouped by %s", async (groupBy, list) => {
    state.groupBy = groupBy;
    const { rerender } = render(page());
    await waitFor(() => expect(state.calls).toEqual([list]));
    rerender(page());
    await settle();
    expect(state.calls).toEqual([list]);
  });

  it("load nothing for another grouping", async () => {
    state.groupBy = "state";
    render(page());
    await settle();
    expect(state.calls).toEqual([]);
  });

  it("load nothing when the list is already there", async () => {
    Object.assign(state, { groupBy: "module", loaded: true });
    render(page());
    await settle();
    expect(state.calls).toEqual([]);
  });

  it("do not ask again and again after a failure", async () => {
    Object.assign(state, { groupBy: "module", succeeds: false });
    const { rerender } = render(page());
    await waitFor(() => expect(state.calls).toEqual(["modules"]));
    rerender(page());
    await settle();
    expect(state.calls).toEqual(["modules"]);
  });
});
