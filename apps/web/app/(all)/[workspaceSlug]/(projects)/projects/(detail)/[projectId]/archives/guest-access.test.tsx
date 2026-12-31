// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ComponentType } from "react";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EUserPermissions } from "@plane/constants";
import { IssueService } from "@/services/issue/issue.service";
import type { RootStore } from "@/store/root.store";
import { BaseUserPermissionStore } from "@/store/user/base-permissions.store";
import ArchivedCyclesPage from "./cycles/page";
import ArchivedWorkItemPage from "./issues/(detail)/[archivedIssueId]/page";
import ArchivedWorkItemsPage from "./issues/(list)/page";
import ArchivedModulesPage from "./modules/page";

/**
 * The API refuses guests the archived work items and cycles, but gives them the archived modules and the archived
 * work items they may see. The pages follow it, and ask for nothing before the role is known.
 */

let permissions: BaseUserPermissionStore;
const mocks = vi.hoisted(() => ({
  lists: [] as string[],
  fetchIssue: vi.fn(),
  getIssueById: vi.fn(),
  allRoles: vi.fn(),
  projectRole: vi.fn(),
  joinProject: vi.fn(),
}));

vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => {} }) }));
vi.mock("@/hooks/store/user", () => ({ useUserPermissions: () => permissions }));
// The services reject with the HTTP response.
vi.mock("@/services/workspace.service", () => ({
  WorkspaceService: class {
    getWorkspaceUserProjectsRole = mocks.allRoles;
  },
}));
vi.mock("@/services/project/project-member.service", () => ({ default: { projectMemberMe: mocks.projectRole } }));
vi.mock("@/services/user.service", () => ({ default: { joinProject: mocks.joinProject } }));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ getProjectById: () => undefined }) }));
vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({ fetchIssue: mocks.fetchIssue, issue: { getIssueById: mocks.getIssueById } }),
}));
vi.mock("@/components/core/page-title", () => ({ PageHead: () => null }));
vi.mock("@/components/auth-screens/not-authorized-view", () => ({ NotAuthorizedView: () => <p>no access</p> }));
// Each list asks for its data as soon as it is drawn.
const list = vi.hoisted(() => (name: string) => () => {
  mocks.lists.push(name);
  return name;
});
vi.mock("@/components/issues/archived-issues-header", () => ({ ArchivedIssuesHeader: () => null }));
vi.mock("@/components/issues/issue-layouts/roots/archived-issue-layout-root", () => ({
  ArchivedIssueLayoutRoot: list("work items"),
}));
vi.mock("@/components/cycles/archived-cycles", () => ({ ArchivedCycleLayoutRoot: list("cycles") }));
vi.mock("@/components/cycles/archived-cycles/header", () => ({ ArchivedCyclesHeader: () => null }));
vi.mock("@/components/modules", () => ({
  ArchivedModuleLayoutRoot: list("modules"),
  ArchivedModulesHeader: () => null,
}));
vi.mock("@/components/issues/issue-detail", () => ({ IssueDetailRoot: () => <p>the work item</p> }));

const show = (page: unknown) => {
  const Page = page as ComponentType<{ params: Record<string, string> }>;
  return render(
    <SWRConfig value={{ provider: () => new Map(), errorRetryInterval: 5, errorRetryCount: 1 }}>
      <Page params={{ workspaceSlug: "acme", projectId: "project", archivedIssueId: "one" }} />
    </SWRConfig>
  );
};

/** What the workspace layout asks for: the user's roles in all the projects. */
const loadRoles = (roles: Record<string, EUserPermissions>) => {
  mocks.allRoles.mockResolvedValue(roles);
  return act(async () => void (await permissions.fetchUserProjectPermissions("acme")));
};
const settle = () => act(async () => void (await new Promise((resolve) => setTimeout(resolve, 60))));

beforeEach(() => {
  vi.resetAllMocks();
  mocks.lists = [];
  mocks.projectRole.mockReturnValue(new Promise(() => {}));
  permissions = new BaseUserPermissionStore({
    router: {},
    projectRoot: { project: { fetchProjectDetails: () => {} } },
  } as unknown as RootStore);
});

afterEach(cleanup);

const isRefused = () => screen.queryByText("no access") !== null;

describe.each([
  ["work items", ArchivedWorkItemsPage],
  ["cycles", ArchivedCyclesPage],
])("archived %s", (_name, page) => {
  it("tell a guest that they have no access, and ask for no list", async () => {
    show(page);
    // The role is still loading: neither a refusal nor a request
    expect(isRefused()).toBe(false);
    await loadRoles({ project: EUserPermissions.GUEST });
    expect(isRefused()).toBe(true);
    expect(mocks.lists).toEqual([]);
  });
});

describe.each([
  ["work items", ArchivedWorkItemsPage],
  ["cycles", ArchivedCyclesPage],
  ["modules", ArchivedModulesPage],
])("archived %s", (name, page) => {
  it.each([EUserPermissions.MEMBER, EUserPermissions.ADMIN])("open for role %s once it is known", async (role) => {
    show(page);
    await loadRoles({ project: role });
    expect(isRefused()).toBe(false);
    expect(mocks.lists).toEqual([name]);
  });

  it("tell somebody outside the project that they have no access", async () => {
    mocks.projectRole.mockRejectedValue({ status: 404 });
    show(page);
    await loadRoles({ other: EUserPermissions.ADMIN });
    await settle();
    expect(isRefused()).toBe(true);
    expect(mocks.lists).toEqual([]);
    // They join it
    mocks.joinProject.mockResolvedValue({});
    await act(async () => void (await permissions.joinProject("acme", "project")));
    expect(isRefused()).toBe(false);
    expect(mocks.lists).toEqual([name]);
  });

  it("do not refuse a new project that the loaded roles do not have yet", async () => {
    let answer: ((membership: { role: EUserPermissions }) => void) | undefined;
    mocks.projectRole.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    await loadRoles({ other: EUserPermissions.ADMIN });
    show(page);
    await settle();
    expect(isRefused()).toBe(false);
    expect(mocks.lists).toEqual([]);
    await act(async () => answer?.({ role: EUserPermissions.MEMBER }));
    expect(mocks.lists).toEqual([name]);
  });

  it("open when the request for all the roles fails for good", async () => {
    mocks.allRoles.mockRejectedValue({ status: 500 });
    await act(async () => void (await permissions.fetchUserProjectPermissions("acme").catch(() => {})));
    mocks.projectRole.mockResolvedValue({ role: EUserPermissions.MEMBER });
    show(page);
    await settle();
    expect(mocks.lists).toEqual([name]);
  });

  it("do not take a failed answer about the role for a refusal", async () => {
    mocks.projectRole.mockRejectedValue({ status: 500 });
    show(page);
    await settle();
    expect(mocks.projectRole).toHaveBeenCalled();
    expect(isRefused()).toBe(false);
    expect(mocks.lists).toEqual([]);
  });
});

it("archived modules open for a guest", async () => {
  await loadRoles({ project: EUserPermissions.GUEST });
  show(ArchivedModulesPage);
  expect(isRefused()).toBe(false);
  expect(mocks.lists).toEqual(["modules"]);
});

describe("an archived work item", () => {
  it("says that it is closed to the user when the API refuses it", async () => {
    const refusal = { response: { status: 403, data: { error: "You are not allowed to view this issue" } } };
    const service = new IssueService();
    vi.spyOn(service, "get").mockRejectedValue(refusal);
    mocks.fetchIssue.mockImplementation((...args: [string, string, string]) => service.retrieve(...args));
    show(ArchivedWorkItemPage);
    await waitFor(() => expect(screen.queryByText("no access")).not.toBeNull());
  });

  it("does not say so for another failure", async () => {
    mocks.fetchIssue.mockRejectedValue({ error: "Something went wrong", status: 500 });
    show(ArchivedWorkItemPage);
    await waitFor(() => expect(mocks.fetchIssue).toHaveBeenCalled());
    await act(async () => {});
    expect(screen.queryByText("no access")).toBeNull();
  });

  it("opens for a guest who may see it", async () => {
    await loadRoles({ project: EUserPermissions.GUEST });
    mocks.fetchIssue.mockResolvedValue({ id: "one" });
    mocks.getIssueById.mockReturnValue({ id: "one", name: "Mine", project_id: "project" });
    show(ArchivedWorkItemPage);
    expect(await screen.findByText("the work item")).not.toBeNull();
    expect(screen.queryByText("no access")).toBeNull();
  });
});
