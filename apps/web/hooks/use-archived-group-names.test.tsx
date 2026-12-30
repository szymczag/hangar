// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, renderHook, waitFor } from "@testing-library/react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TIssueGroupByOptions } from "@plane/types";
import { useArchivedGroupNames } from "./use-archived-group-names";

const state = vi.hoisted(() => ({
  known: new Set<string>(),
  isMember: true,
  calls: [] as string[],
}));

vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme", projectId: "project" }) }));
vi.mock("./store/user", () => ({ useUserPermissions: () => ({ allowPermissions: () => state.isMember }) }));
const request = (name: string, learns: string[]) => async () => {
  state.calls.push(name);
  learns.forEach((id) => state.known.add(id));
};
const getById = (id: string) => (state.known.has(id) ? { id } : null);
vi.mock("./store/use-cycle", () => ({
  useCycle: () => ({
    getProjectCycleDetails: () => [{ id: "active" }],
    getCycleById: getById,
    fetchArchivedCycles: request("archived cycles", ["old"]),
    fetchAllCycles: request("cycles", ["new"]),
  }),
}));
vi.mock("./store/use-module", () => ({
  useModule: () => ({
    getProjectModuleDetails: () => [{ id: "active" }],
    getModuleById: getById,
    fetchArchivedModules: request("archived modules", ["old"]),
    fetchModules: request("modules", ["new"]),
  }),
}));

const use = (answer: object, groupBy: TIssueGroupByOptions, subGroupBy: TIssueGroupByOptions = null) =>
  renderHook(() => useArchivedGroupNames(answer as never, groupBy, subGroupBy), {
    wrapper: ({ children }) => <SWRConfig value={{ provider: () => new Map() }}>{children}</SWRConfig>,
  });
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

beforeEach(() => {
  state.known = new Set(["active"]);
  state.isMember = true;
  state.calls = [];
});
afterEach(cleanup);

describe("the names of archived groups", () => {
  it.each([
    ["without an archived group", { active: ["1"], None: ["2"] }, "module"],
    ["for an archived group without work items", { active: ["1"], old: [] }, "cycle"],
    ["for another grouping", { old: ["1"] }, "state"],
  ] as const)("are not asked for %s", async (_, answer, groupBy) => {
    use(answer, groupBy);
    await settle();
    expect(state.calls).toEqual([]);
  });

  it("are not asked for again once they are known", async () => {
    state.known.add("old");
    use({ old: ["1"] }, "module");
    await settle();
    expect(state.calls).toEqual([]);
  });

  it("are loaded once, for a group and for a sub-group", async () => {
    use({ old: ["1"] }, "module");
    await waitFor(() => expect(state.calls).toEqual(["archived modules"]));
    state.calls = [];
    state.known.delete("old");
    use({ urgent: { old: ["1"] } }, "priority", "cycle");
    await waitFor(() => expect(state.calls).toEqual(["archived cycles"]));
    await settle();
    expect(state.calls).toEqual(["archived cycles"]);
  });

  it("are followed by the active ones when a group is not archived but new", async () => {
    use({ new: ["1"] }, "module");
    await waitFor(() => expect(state.calls).toEqual(["archived modules", "modules"]));
  });

  it("are not asked for by a guest", async () => {
    state.isMember = false;
    const { rerender } = use({ old: ["1"] }, "cycle");
    await waitFor(() => expect(state.calls).toEqual(["cycles"]));
    rerender();
    await settle();
    expect(state.calls).toEqual(["cycles"]);
  });
});
