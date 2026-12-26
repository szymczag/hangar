/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { isMemberInfoRefusal } from "@/store/user/base-permissions.store";
import { WorkspaceService } from "./workspace.service";

afterEach(() => vi.restoreAllMocks());

// Path segments that would leave the invitation path if sent as they are.
const SLUG = "../users/me?x=1";
const ID = "../../a#b";
const ENCODED = "/api/workspaces/..%2Fusers%2Fme%3Fx%3D1/invitations/..%2F..%2Fa%23b/";

describe("WorkspaceService invitation paths", () => {
  it("encodes the slug and id when reading an invitation", async () => {
    const service = new WorkspaceService();
    const get = vi.spyOn(service, "get").mockResolvedValue({ data: {} } as never);
    await service.getWorkspaceInvitation(SLUG, ID);
    expect(get).toHaveBeenCalledWith(`${ENCODED}join/`, { headers: {} });
  });

  it("rejects with the request error when an invitation cannot be read", async () => {
    const service = new WorkspaceService();
    const error = { response: { status: 404, data: { error: "gone" } } };
    vi.spyOn(service, "get").mockRejectedValue(error);
    await expect(service.getWorkspaceInvitation("acme", "id")).rejects.toBe(error);
  });

  it("encodes the slug and id when joining", async () => {
    const service = new WorkspaceService();
    const post = vi.spyOn(service, "post").mockResolvedValue({ data: {} } as never);
    await service.joinWorkspace(SLUG, ID, { accepted: true });
    expect(post).toHaveBeenCalledWith(`${ENCODED}join/`, { accepted: true }, { headers: {} });
  });

  it("encodes the slug and id when changing or withdrawing an invitation", async () => {
    const service = new WorkspaceService();
    const patch = vi.spyOn(service, "patch").mockResolvedValue({ data: {} } as never);
    const del = vi.spyOn(service, "delete").mockResolvedValue({ data: {} } as never);
    await service.updateWorkspaceInvitation(SLUG, ID, { role: 15 });
    await service.deleteWorkspaceInvitations(SLUG, ID);
    expect(patch).toHaveBeenCalledWith(ENCODED, { role: 15 });
    expect(del).toHaveBeenCalledWith(ENCODED);
  });
});

describe("WorkspaceService project roles", () => {
  it("rejects with the HTTP response, so a caller can tell a refusal by its status", async () => {
    const service = new WorkspaceService();
    const response = { status: 403, data: { detail: "refused" } };
    vi.spyOn(service, "get").mockRejectedValue({ response });
    await expect(service.getWorkspaceUserProjectsRole("acme")).rejects.toBe(response);
  });

  it("rejects with the original error when there is no response, which is not a refusal", async () => {
    const service = new WorkspaceService();
    const error = Object.assign(new Error("Network Error"), { code: "ERR_NETWORK" });
    vi.spyOn(service, "get").mockRejectedValue(error);
    const rejection = await service.getWorkspaceUserProjectsRole("acme").catch((reason: unknown) => reason);
    expect(rejection).toBe(error);
    expect(isMemberInfoRefusal(rejection)).toBe(false);
    expect(isMemberInfoRefusal({ status: 403 })).toBe(true);
  });
});
