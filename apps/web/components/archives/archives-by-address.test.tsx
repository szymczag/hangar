// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, render, screen } from "@testing-library/react";
import { observable, runInAction } from "mobx";
import { observer } from "mobx-react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ArchivedCycleLayoutRoot } from "@/components/cycles/archived-cycles";
import { ArchivedModuleLayoutRoot } from "@/components/modules/archived-modules";
import { CycleStore } from "@/store/cycle.store";
import { ModulesStore } from "@/store/module.store";
import type { CoreRootStore } from "@/store/root.store";

/**
 * The archives are outside the project layout that loads the project's active cycles and modules, so an archive opened
 * by address has only its own request to go by.
 */

type Item = { id: string; name: string; project_id: string; archived_at: string | null };

const api = vi.hoisted(() => ({ active: vi.fn(), archived: vi.fn(), restore: vi.fn(), archive: vi.fn() }));
const router = observable({ projectId: "one" });
const stores = vi.hoisted(() => ({ cycle: null as unknown, module: null as unknown }));

vi.mock("@/services/cycle.service", () => ({
  CycleService: class {
    getCyclesWithParams = api.active;
  },
}));
vi.mock("@/services/module.service", () => ({
  ModuleService: class {
    getModules = api.active;
  },
}));
vi.mock("@/services/cycle_archive.service", () => ({
  CycleArchiveService: class {
    getArchivedCycles = api.archived;
    restoreCycle = api.restore;
    archiveCycle = api.archive;
  },
}));
vi.mock("@/services/module_archive.service", () => ({
  ModuleArchiveService: class {
    getArchivedModules = api.archived;
    restoreModule = api.restore;
    archiveModule = api.archive;
  },
}));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme", projectId: router.projectId }) }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/use-cycle", () => ({ useCycle: () => stores.cycle }));
vi.mock("@/hooks/store/use-module", () => ({ useModule: () => stores.module }));
vi.mock("@/hooks/store/use-cycle-filter", () => ({ useCycleFilter: () => ({ archivedCyclesSearchQuery: "" }) }));
vi.mock("@/hooks/store/use-module-filter", () => ({ useModuleFilter: () => ({}) }));
vi.mock("@/components/ui/loader/cycle-module-list-loader", () => ({
  CycleModuleListLayoutLoader: () => <p>loading</p>,
}));
vi.mock("@plane/blocks/empty-state", () => ({
  EmptyStateDetailed: ({ title }: { title: string }) => <p>{title}</p>,
  EmptyStateCompact: ({ title }: { title: string }) => <p>{title}</p>,
}));
vi.mock("@/components/cycles/applied-filters", () => ({ CycleAppliedFiltersList: () => null }));
vi.mock("@/components/cycles/list", () => ({
  CyclesList: ({ cycleIds }: { cycleIds: string[] }) => <p>{`list: ${cycleIds.join(", ")}`}</p>,
}));
vi.mock("@/components/modules", async () => {
  const mobx = await import("mobx-react");
  return {
    ModuleAppliedFiltersList: () => null,
    ArchivedModulesView: mobx.observer(({ projectId }: { projectId: string }) => (
      <p>{`list: ${(stores.module as ModulesStore).getFilteredArchivedModuleIds(projectId)?.join(", ")}`}</p>
    )),
  };
});

const item = (id: string, project_id: string, archived = true): Item => ({
  id,
  name: id,
  project_id,
  archived_at: archived ? "2026-12-01T00:00:00Z" : null,
});

const cases = [
  {
    name: "cycles",
    Root: ArchivedCycleLayoutRoot,
    empty: "workspace_empty_state.archive_cycles.title",
    loadActive: () => (stores.cycle as CycleStore).fetchAllCycles("acme", "one"),
    archive: (id: string) => (stores.cycle as CycleStore).archiveCycle("acme", "one", id),
    restore: (id: string) => (stores.cycle as CycleStore).restoreCycle("acme", "one", id),
    activeIds: () => (stores.cycle as CycleStore).currentProjectCycleIds,
  },
  {
    name: "modules",
    Root: ArchivedModuleLayoutRoot,
    empty: "workspace_empty_state.archive_modules.title",
    loadActive: () => (stores.module as ModulesStore).fetchModules("acme", "one"),
    archive: (id: string) => (stores.module as ModulesStore).archiveModule("acme", "one", id),
    restore: (id: string) => (stores.module as ModulesStore).restoreModule("acme", "one", id),
    activeIds: () => (stores.module as ModulesStore).projectModuleIds,
  },
];

beforeEach(() => {
  vi.resetAllMocks();
  runInAction(() => (router.projectId = "one"));
  const root = {
    router,
    favorite: { entityMap: {} },
    cycleFilter: { getArchivedFiltersByProjectId: () => ({}), archivedCyclesSearchQuery: "" },
    moduleFilter: {
      getDisplayFiltersByProjectId: () => ({ order_by: "name" }),
      getArchivedFiltersByProjectId: () => ({}),
      archivedModulesSearchQuery: "",
    },
  } as unknown as CoreRootStore;
  stores.cycle = new CycleStore(root);
  stores.module = new ModulesStore(root);
  api.active.mockResolvedValue([item("active", "one", false)]);
  api.archived.mockImplementation(async (_slug: string, projectId: string) => [item(`old-${projectId}`, projectId)]);
});

afterEach(cleanup);

describe.each(cases)("archived $name", ({ Root, empty, loadActive, archive, restore, activeIds }) => {
  const Page = observer(() => <Root key={router.projectId} />);
  const open = async () => {
    render(
      <SWRConfig
        value={{ provider: () => new Map(), dedupingInterval: 0, errorRetryInterval: 100, errorRetryCount: 1 }}
      >
        <Page />
      </SWRConfig>
    );
    await act(async () => {});
  };

  it("open by address with the archive's own request only", async () => {
    await open();
    expect(screen.queryByText("list: old-one")).not.toBeNull();
    expect(api.active).not.toHaveBeenCalled();
    // The active list still has to be loaded by the pages that show it
    expect(activeIds()).toBeNull();
  });

  it("keep loading after the active list, until the archive has come", async () => {
    await loadActive();
    let answer: ((items: Item[]) => void) | undefined;
    api.archived.mockReturnValue(new Promise<Item[]>((resolve) => (answer = resolve)));
    await open();
    expect(screen.queryByText("loading")).not.toBeNull();
    expect(screen.queryByText(empty)).toBeNull();
    await act(async () => answer?.([item("old-one", "one")]));
    expect(screen.queryByText("list: old-one")).not.toBeNull();
  });

  it("say that an empty archive is empty", async () => {
    api.archived.mockResolvedValue([]);
    await open();
    expect(screen.queryByText(empty)).not.toBeNull();
  });

  it.each([false, true])("say that the request failed, and recover (active list loaded: %s)", async (withActive) => {
    if (withActive) await loadActive();
    api.archived.mockRejectedValueOnce({ error: "Server error" });
    await open();
    expect(screen.queryByText("common_empty_state.server_error.title")).not.toBeNull();
    expect(screen.queryByText(empty)).toBeNull();
    expect(await screen.findByText("list: old-one")).not.toBeNull();
  });

  it("load the archive of the project switched to", async () => {
    await open();
    await act(async () => runInAction(() => (router.projectId = "two")));
    expect(screen.queryByText("list: old-two")).not.toBeNull();
    expect(screen.queryByText("list: old-one")).toBeNull();
  });

  it("follow archiving and restoring", async () => {
    await loadActive();
    api.archive.mockResolvedValue({ archived_at: "2026-12-02T00:00:00Z" });
    api.restore.mockResolvedValue({});
    await open();
    await act(async () => archive("active"));
    expect(document.body.textContent).toContain("active");
    await act(async () => restore("active"));
    expect(document.body.textContent).not.toContain("active");
    await act(async () => restore("old-one"));
    expect(screen.queryByText(empty)).not.toBeNull();
  });
});
