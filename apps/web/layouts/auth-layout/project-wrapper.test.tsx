// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The project's data (labels, states, members and so on) is requested once
 * the user's role in the project is known, and again when that role changes.
 * The role used to be part of the request keys while it was still unknown, so
 * a project opened by its link sent every request twice (FORK.md row 325).
 */

import { act, cleanup, render } from "@testing-library/react";
import { SWRConfig } from "swr";
import type { Cache } from "swr";
import { WEB_SWR_CONFIG } from "@plane/constants";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const requests = vi.hoisted(() => ({
  // The requests that wait for the role.
  preferences: vi.fn(async () => undefined),
  labels: vi.fn(async () => undefined),
  members: vi.fn(async () => undefined),
  states: vi.fn(async () => undefined),
  intakeState: vi.fn(async () => undefined),
  estimates: vi.fn(async () => undefined),
  cycles: vi.fn(async (): Promise<unknown[]> => []),
  modules: vi.fn(async (): Promise<unknown[]> => []),
  views: vi.fn(async (): Promise<unknown[]> => []),
}));
const fetchProjectDetails = vi.hoisted(() => vi.fn());
const projectMemberMe = vi.hoisted(() => vi.fn());
const getWorkspaceUserProjectsRole = vi.hoisted(() => vi.fn());
const joinProject = vi.hoisted(() => vi.fn());
// The real stores: permissions, and the three that catch a failed request.
const stores = vi.hoisted(() => ({
  permissions: undefined as unknown,
  cycle: undefined as unknown,
  module: undefined as unknown,
  view: undefined as unknown,
}));

vi.mock("@/components/auth-screens/project/project-access-restriction", () => ({
  ProjectAccessRestriction: (props: { errorStatusCode?: number; handleJoinProject: () => void }) => (
    <button
      type="button"
      data-testid="restriction"
      data-status={props.errorStatusCode}
      onClick={props.handleJoinProject}
    >
      join
    </button>
  ),
}));
vi.mock("@/hooks/store/estimates", () => ({
  useProjectEstimates: () => ({ getProjectEstimates: requests.estimates }),
}));
vi.mock("@/hooks/store/use-cycle", () => ({ useCycle: () => stores.cycle }));
vi.mock("@/hooks/store/use-label", () => ({ useLabel: () => ({ fetchProjectLabels: requests.labels }) }));
vi.mock("@/hooks/store/use-member", () => ({
  useMember: () => ({
    project: { fetchProjectMembers: requests.members, fetchProjectUserProperties: requests.preferences },
  }),
}));
vi.mock("@/hooks/store/use-module", () => ({ useModule: () => stores.module }));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ fetchProjectDetails }) }));
vi.mock("@/hooks/store/use-project-state", () => ({
  useProjectState: () => ({ fetchProjectStates: requests.states, fetchProjectIntakeState: requests.intakeState }),
}));
vi.mock("@/hooks/store/use-project-view", () => ({ useProjectView: () => stores.view }));
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({ data: { id: "user-1" } }),
  useUserPermissions: () => stores.permissions,
}));
vi.mock("@/hooks/use-timeline-chart", () => ({ useTimeLineChart: () => ({ initGantt: () => undefined }) }));
// The requests behind the real stores.
vi.mock("@/services/cycle.service", () => ({
  CycleService: class {
    getCyclesWithParams = requests.cycles;
  },
}));
vi.mock("@/services/module.service", () => ({
  ModuleService: class {
    getModules = requests.modules;
  },
}));
vi.mock("@/services/view.service", () => ({
  ViewService: class {
    getViews = requests.views;
  },
}));
vi.mock("@/services/workspace.service", () => ({
  WorkspaceService: class {
    getWorkspaceUserProjectsRole = getWorkspaceUserProjectsRole;
  },
}));
vi.mock("@/services/project/project-member.service", () => ({ default: { projectMemberMe } }));
vi.mock("@/services/user.service", () => ({ default: { joinProject } }));

import { runInAction } from "mobx";
import type { IWorkspaceMemberMe } from "@plane/types";
import { CycleStore } from "@/store/cycle.store";
import { ModulesStore } from "@/store/module.store";
import { ProjectViewStore } from "@/store/project-view.store";
import type { RootStore } from "@/store/root.store";
import { BaseUserPermissionStore } from "@/store/user/base-permissions.store";
import { ProjectAuthWrapper } from "./project-wrapper";

const NEVER = new Promise<never>(() => undefined);
const NONE = Object.fromEntries(Object.keys(requests).map((name) => [name, 0]));
const each = (count: number) => Object.fromEntries(Object.keys(requests).map((name) => [name, count]));
const sent = () =>
  Object.fromEntries(Object.entries(requests).map(([name, request]) => [name, request.mock.calls.length]));

const wait = (ms = 5) => act(async () => new Promise<void>((resolve) => setTimeout(resolve, ms)));

const page = (projectId: string, cache: Cache) => (
  <SWRConfig value={{ ...WEB_SWR_CONFIG, provider: () => cache, dedupingInterval: 0, errorRetryInterval: 10 }}>
    <ProjectAuthWrapper workspaceSlug="acme" projectId={projectId}>
      <div data-testid="content" />
    </ProjectAuthWrapper>
  </SWRConfig>
);

describe("ProjectAuthWrapper", () => {
  let store: BaseUserPermissionStore;
  let cache: Cache;

  beforeEach(() => {
    vi.clearAllMocks();
    Object.values(requests).forEach((request) => request.mockReset());
    fetchProjectDetails.mockReset().mockResolvedValue({ id: "project-1" });
    projectMemberMe.mockReset().mockReturnValue(NEVER);
    getWorkspaceUserProjectsRole.mockReset();
    joinProject.mockReset().mockResolvedValue({ message: "joined" });
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    cache = new Map() as Cache;
    store = new BaseUserPermissionStore({
      router: { workspaceSlug: "acme" },
      projectRoot: { project: { fetchProjectDetails } },
    } as unknown as RootStore);
    stores.permissions = store;
    const root = { router: { workspaceSlug: "acme", projectId: "project-1" } } as unknown as RootStore;
    stores.cycle = new CycleStore(root);
    stores.module = new ModulesStore(root);
    stores.view = new ProjectViewStore(root);
    runInAction(() => {
      store.workspaceUserInfo.acme = { id: "member-1", role: 15 } as unknown as IWorkspaceMemberMe;
    });
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  const answerRoles = async (roles: Record<string, number>) => {
    getWorkspaceUserProjectsRole.mockResolvedValueOnce(roles);
    await act(async () => void (await store.fetchUserProjectPermissions("acme")));
    await wait();
  };

  it("waits for the role, then sends each request once", async () => {
    const view = render(page("project-1", cache));
    await wait();
    expect(sent()).toEqual(NONE);

    await answerRoles({ "project-1": 15 });
    expect(view.queryByTestId("content")).not.toBeNull();
    expect(sent()).toEqual(each(1));

    // The project membership answers later with the same role.
    await act(async () => {
      projectMemberMe.mockResolvedValue({ id: "membership-1", role: 15 });
      await store.fetchUserProjectInfo("acme", "project-1");
    });
    await wait();
    expect(sent()).toEqual(each(1));
  });

  it("sends each request once when the role is already known", async () => {
    await answerRoles({ "project-1": 5 });
    render(page("project-1", cache));
    await wait();
    expect(sent()).toEqual(each(1));
  });

  it.each([403, 404, 409])("shows the %i screen to a user without a role, without asking for data", async (status) => {
    fetchProjectDetails.mockRejectedValue({ status });
    projectMemberMe.mockRejectedValue({ status: 404 });
    const view = render(page("project-1", cache));
    await answerRoles({ "project-2": 15 });

    expect(view.queryByTestId("content")).toBeNull();
    expect(view.getByTestId("restriction").dataset.status).toBe(String(status));
    expect(sent()).toEqual(NONE);
  });

  it("loads the data after joining from the join screen", async () => {
    fetchProjectDetails.mockRejectedValueOnce({ status: 409 });
    projectMemberMe.mockRejectedValueOnce({ status: 404 });
    const view = render(page("project-1", cache));
    await answerRoles({});

    await act(async () => view.getByTestId("restriction").click());
    await wait();

    expect(joinProject).toHaveBeenCalledWith("acme", ["project-1"]);
    expect(view.queryByTestId("content")).not.toBeNull();
    expect(sent()).toEqual(each(1));
  });

  it("loads the data once a failed roles request succeeds", async () => {
    render(page("project-1", cache));
    getWorkspaceUserProjectsRole.mockRejectedValueOnce({ status: 500 });
    await act(async () => void (await store.fetchUserProjectPermissions("acme").catch(() => undefined)));
    await wait();
    expect(sent()).toEqual(NONE);

    await answerRoles({ "project-1": 15 });
    expect(sent()).toEqual(each(1));
  });

  it("loads the data from the project membership alone while the roles request keeps failing", async () => {
    // The first answer fails as well; the data library asks again.
    projectMemberMe.mockRejectedValueOnce({ status: 500 }).mockResolvedValue({ id: "membership-1", role: 15 });
    const view = render(page("project-1", cache));
    await wait(200);

    expect(projectMemberMe).toHaveBeenCalledTimes(2);
    expect(view.queryByTestId("content")).not.toBeNull();
    expect(sent()).toEqual(each(1));
  });

  it("asks for the data again when the role changes, on the same screen", async () => {
    const view = render(page("project-1", cache));
    await answerRoles({ "project-1": 15 });
    const content = view.getByTestId("content");

    await answerRoles({ "project-1": 5 });
    expect(view.getByTestId("content")).toBe(content);
    expect(sent()).toEqual(each(2));
  });

  it("loads the data of the next project once", async () => {
    const view = render(page("project-1", cache));
    await answerRoles({ "project-1": 15, "project-2": 20 });
    view.rerender(page("project-2", cache));
    await wait();
    expect(sent()).toEqual(each(2));
    expect(requests.labels).toHaveBeenLastCalledWith("acme", "project-2");
  });

  it.each(["cycles", "modules", "views"] as const)("asks for the %s again after a failed request", async (name) => {
    requests[name].mockRejectedValueOnce({ error: "failed" });
    render(page("project-1", cache));
    await answerRoles({ "project-1": 15 });
    await wait(400);

    // The empty list that follows is an answer, so it is not asked for again.
    expect(sent()).toEqual({ ...each(1), [name]: 2 });
  });

  it("stops asking for the cycles, modules and views after three more failures", async () => {
    for (const name of ["cycles", "modules", "views"] as const) requests[name].mockRejectedValue({ error: "refused" });
    render(page("project-1", cache));
    await answerRoles({ "project-1": 15 });
    await wait(600);

    expect(sent()).toEqual({ ...each(1), cycles: 4, modules: 4, views: 4 });
  });

  it("gives a workspace admin the admin role from the start, whatever the project role is", async () => {
    runInAction(() => {
      store.workspaceUserInfo.acme = { id: "member-1", role: 20 } as unknown as IWorkspaceMemberMe;
    });
    const view = render(page("project-1", cache));
    await answerRoles({ "project-1": 5 });
    expect(store.getProjectRoleByWorkspaceSlugAndProjectId("acme", "project-1")).toBe(20);
    expect(view.queryByTestId("content")).not.toBeNull();
    expect(sent()).toEqual(each(1));

    // Another project role leaves the admin role, and so the data, as it is.
    await answerRoles({ "project-1": 15 });
    expect(sent()).toEqual(each(1));
  });

  it("closes the page of a user removed from the project, without asking for data", async () => {
    const view = render(page("project-1", cache));
    await answerRoles({ "project-1": 15 });
    expect(view.queryByTestId("content")).not.toBeNull();

    await answerRoles({});
    expect(view.queryByTestId("content")).toBeNull();
    expect(view.queryByTestId("restriction")).not.toBeNull();
    expect(sent()).toEqual(each(1));
  });
});
