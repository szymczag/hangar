/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * A refused member information request (403 or 404) means the user is no
 * longer a member of that workspace: the store drops what it knew about the
 * user's roles there, so no screen keeps showing a role that is gone. Any other
 * failure (no response, 5xx, 408, 429) keeps it, so a flaky network never
 * takes the workspace away (FORK.md row 253).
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

const seeded = () => {
  const store = new BaseUserPermissionStore({} as RootStore);
  store.workspaceUserInfo = {
    acme: { role: 15 },
    beta: { role: 20 },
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
    expect(store.workspaceInfoBySlug("beta")).toEqual({ role: 20 });
    expect(store.projectUserInfo.beta).toEqual({ "project-2": { role: 20 } });
    expect(store.workspaceProjectsPermissions.beta).toEqual({ "project-2": 20 });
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
    expect(store.workspaceInfoBySlug("acme")).toEqual({ role: 15 });
    expect(store.projectUserInfo.acme).toEqual({ "project-1": { role: 15 } });
    expect(store.workspaceProjectsPermissions.acme).toEqual({ "project-1": 15 });
  });

  it("stores the member information and clears the loader on success", async () => {
    const store = seeded();
    workspaceMemberMe.mockResolvedValue({ role: 5 });

    await expect(store.fetchUserWorkspaceInfo("acme")).resolves.toEqual({ role: 5 });

    expect(store.loader).toBe(false);
    expect(store.workspaceInfoBySlug("acme")).toEqual({ role: 5 });
  });
});
