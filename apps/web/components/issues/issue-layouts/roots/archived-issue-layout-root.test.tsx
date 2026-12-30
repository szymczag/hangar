// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { sortBy } from "lodash-es";
import { observable, runInAction } from "mobx";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CycleSelect } from "@/components/dropdowns/cycle/cycle-select";
import { ModuleSelect } from "@/components/dropdowns/module/module-select";

/**
 * The archive is outside the project layout that loads the project's cycles and modules. The columns of a grouped
 * list are built from them, and the cards take the names from them.
 */

type Named = { id: string; name: string };

const mocks = vi.hoisted(() => ({
  store: { groupBy: null as string | null, cycles: null as unknown, modules: null as unknown },
  succeeds: true,
  calls: [] as string[],
}));
const store = observable(mocks.store) as { groupBy: string | null; cycles: Named[] | null; modules: Named[] | null };

const load = (list: "cycles" | "modules", loaded: Named[]) => async () => {
  mocks.calls.push(list);
  if (mocks.succeeds) runInAction(() => (store[list] = loaded));
};
const find = (list: Named[] | null, id: string) => list?.find((item) => item.id === id) ?? null;

vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme", projectId: "project" }) }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/use-issues", () => ({
  useIssues: () => ({
    issuesFilter: {
      getIssueFilters: () => ({}),
      issueFilters: { displayFilters: { group_by: store.groupBy } },
      fetchFilters: async () => {},
      updateFilterExpression: () => {},
    },
  }),
}));
vi.mock("@/hooks/store/use-cycle", () => ({
  useCycle: () => ({
    getProjectCycleDetails: () => store.cycles,
    getCycleById: (id: string) => find(store.cycles, id),
    fetchAllCycles: load("cycles", [{ id: "cycle", name: "Next sprint" }]),
  }),
}));
vi.mock("@/hooks/store/use-module", () => ({
  useModule: () => ({
    getProjectModuleDetails: () => store.modules,
    getModuleById: (id: string) => find(store.modules, id),
    fetchModules: load("modules", [{ id: "module", name: "Export overhaul" }]),
  }),
}));
vi.mock("@plane/blocks/property-select", () => ({
  CycleSelect: ({ value }: { value: Named | null }) => <p>Cycle chip: {value?.name ?? "empty"}</p>,
  ModuleSelect: ({ value }: { value: Named[] }) => <p>Module chip: {value.map(({ name }) => name).join()}</p>,
}));
vi.mock("@/components/work-item-filters/filters-hoc/project-level", () => ({
  ProjectLevelWorkItemFiltersHOC: ({ children }: { children: (props: object) => React.ReactNode }) => children({}),
}));
vi.mock("@/components/work-item-filters/filters-row", () => ({ WorkItemFiltersRow: () => null }));
vi.mock("../../peek-overview", () => ({ IssuePeekOverview: () => null }));
// The chips of one card, as the list shows them.
vi.mock("../list/roots/archived-issue-root", () => ({
  ArchivedIssueListLayout: () => (
    <>
      <ModuleSelect multiple projectId="project" value={["module"]} onChange={() => {}} variant="pill-md" />
      <CycleSelect projectId="project" value="cycle" onChange={() => {}} variant="pill-md" />
    </>
  ),
}));

import { ArchivedIssueLayoutRoot } from "./archived-issue-layout-root";

const page = () => (
  <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>
    <ArchivedIssueLayoutRoot />
  </SWRConfig>
);
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

beforeEach(() => {
  runInAction(() => Object.assign(store, { groupBy: null, cycles: null, modules: null }));
  mocks.succeeds = true;
  mocks.calls = [];
});
afterEach(cleanup);

describe("the archived work items", () => {
  it.each(["state", "module"])("name the module and the cycle on the cards when grouped by %s", async (groupBy) => {
    runInAction(() => (store.groupBy = groupBy));
    render(page());
    await waitFor(() => expect(screen.getByText("Module chip: Export overhaul")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("Cycle chip: Next sprint")).toBeTruthy());
    await settle();
    expect(sortBy(mocks.calls)).toEqual(["cycles", "modules"]);
  });

  it("load only the list that is not there yet", async () => {
    runInAction(() => (store.modules = []));
    render(page());
    await waitFor(() => expect(mocks.calls).toEqual(["cycles"]));
    await settle();
    expect(mocks.calls).toEqual(["cycles"]);
  });

  it("do not ask again and again after a failure", async () => {
    mocks.succeeds = false;
    const { rerender } = render(page());
    await waitFor(() => expect(mocks.calls).toHaveLength(2));
    rerender(page());
    await settle();
    expect(sortBy(mocks.calls)).toEqual(["cycles", "modules"]);
  });
});
