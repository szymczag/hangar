/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * For a user who is no longer a member of a workspace the API answers the
 * member information request with 200 and an empty membership, or refuses it
 * (403, 404): the store drops what it knew about the user's roles there, so no
 * screen keeps showing a role that is gone. Any other failure (no response,
 * 5xx, 408, 429) keeps it, so a flaky network never takes the workspace away
 * (FORK.md row 253).
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { RootStore } from "@/store/root.store";

const workspaceMemberMe = vi.fn();

// The service rejects with the HTTP response, or with undefined when there is none.
vi.mock("@/services/workspace.service", () => ({
  WorkspaceService: class {
    workspaceMemberMe = workspaceMemberMe;
  },
}));
vi.mock("@/services/project/project-member.service", () => ({ default: {} }));
vi.mock("@/services/user.service", () => ({ default: {} }));

const { BaseUserPermissionStore } = await import("./base-permissions.store");

// What `WorkspaceMemberUserEndpoint` answers for a user who is not an active
// member: `WorkspaceMemberMeSerializer(None).data` (DRF 3.18), no `id`, `role` null.
const EMPTY_MEMBERSHIP = {
  deleted_at: null,
  role: null,
  company_role: "",
  view_props: null,
  default_props: null,
  issue_props: null,
  is_active: false,
  getting_started_checklist: null,
  tips: null,
  explored_features: null,
  created_by: null,
  updated_by: null,
  workspace: null,
  member: null,
};

const seeded = () => {
  const store = new BaseUserPermissionStore({} as RootStore);
  store.workspaceUserInfo = {
    acme: { id: "member-1", role: 15 },
    beta: { id: "member-2", role: 20 },
  } as unknown as typeof store.workspaceUserInfo;
  store.projectUserInfo = {
    acme: { "project-1": { role: 15 } },
    beta: { "project-2": { role: 20 } },
  } as unknown as typeof store.projectUserInfo;
  store.workspaceProjectsPermissions = {
    acme: { "project-1": 15 },
    beta: { "project-2": 20 },
  } as unknown as typeof store.workspaceProjectsPermissions;
  return store;
};

describe("BaseUserPermissionStore.fetchUserWorkspaceInfo", () => {
  beforeEach(() => {
    workspaceMemberMe.mockReset();
    vi.spyOn(console, "error").mockImplementation(() => undefined);
  });

  it.each([403, 404])("drops the workspace's member information and project roles on a %i", async (status) => {
    const store = seeded();
    const refusal = { status, data: { error: "refused" } };
    workspaceMemberMe.mockRejectedValue(refusal);

    await expect(store.fetchUserWorkspaceInfo("acme")).rejects.toBe(refusal);

    expect(store.loader).toBe(false);
    expect(store.workspaceInfoBySlug("acme")).toBeUndefined();
    expect(store.getWorkspaceRoleByWorkspaceSlug("acme")).toBeUndefined();
    expect(store.projectUserInfo.acme).toBeUndefined();
    expect(store.workspaceProjectsPermissions.acme).toBeUndefined();
    expect(store.getProjectRoleByWorkspaceSlugAndProjectId("acme", "project-1")).toBeUndefined();
    // Other workspaces are untouched.
    expect(store.workspaceInfoBySlug("beta")).toEqual({ id: "member-2", role: 20 });
    expect(store.projectUserInfo.beta).toEqual({ "project-2": { role: 20 } });
    expect(store.workspaceProjectsPermissions.beta).toEqual({ "project-2": 20 });
  });

  it("drops the workspace's member information and project roles when the answer has no membership", async () => {
    const store = seeded();
    workspaceMemberMe.mockResolvedValue(EMPTY_MEMBERSHIP);

    await expect(store.fetchUserWorkspaceInfo("acme")).resolves.toBeUndefined();

    expect(store.loader).toBe(false);
    expect(store.workspaceInfoBySlug("acme")).toBeUndefined();
    expect(store.projectUserInfo.acme).toBeUndefined();
    expect(store.workspaceProjectsPermissions.acme).toBeUndefined();
    expect(store.getProjectRoleByWorkspaceSlugAndProjectId("acme", "project-1")).toBeUndefined();
    expect(store.workspaceInfoBySlug("beta")).toEqual({ id: "member-2", role: 20 });
    expect(store.workspaceProjectsPermissions.beta).toEqual({ "project-2": 20 });
  });

  it.each([
    ["an empty membership", EMPTY_MEMBERSHIP],
    ["no body", undefined],
  ])("stores nothing on a first load answered with %s", async (_label, answer) => {
    const store = new BaseUserPermissionStore({} as RootStore);
    workspaceMemberMe.mockResolvedValue(answer);

    await expect(store.fetchUserWorkspaceInfo("acme")).resolves.toBeUndefined();

    expect(store.loader).toBe(false);
    expect(store.workspaceInfoBySlug("acme")).toBeUndefined();
    expect(store.workspaceUserInfo).toEqual({});
  });

  it.each([
    ["no response", undefined],
    ["a 500", { status: 500 }],
    ["a 502", { status: 502 }],
    ["a 503", { status: 503 }],
    ["a 408", { status: 408 }],
    ["a 429", { status: 429 }],
  ])("keeps the workspace's member information and project roles on %s", async (_label, failure) => {
    const store = seeded();
    workspaceMemberMe.mockRejectedValue(failure);

    await expect(store.fetchUserWorkspaceInfo("acme")).rejects.toBe(failure);

    expect(store.loader).toBe(false);
    expect(store.workspaceInfoBySlug("acme")).toEqual({ id: "member-1", role: 15 });
    expect(store.projectUserInfo.acme).toEqual({ "project-1": { role: 15 } });
    expect(store.workspaceProjectsPermissions.acme).toEqual({ "project-1": 15 });
  });

  it("stores the member information and clears the loader on success", async () => {
    const store = seeded();
    workspaceMemberMe.mockResolvedValue({ id: "member-1", role: 5 });

    await expect(store.fetchUserWorkspaceInfo("acme")).resolves.toEqual({ id: "member-1", role: 5 });

    expect(store.loader).toBe(false);
    expect(store.workspaceInfoBySlug("acme")).toEqual({ id: "member-1", role: 5 });
    expect(store.workspaceProjectsPermissions.acme).toEqual({ "project-1": 15 });
  });
});
