/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { ProjectMemberService } from "./project-member.service";

afterEach(() => vi.restoreAllMocks());

// Path segments that would leave the invitation path if sent as they are.
const LINK = { slug: "../users/me?x=1", projectId: "../p", invitationId: "../../a#b" };
const ENCODED = "/api/workspaces/..%2Fusers%2Fme%3Fx%3D1/projects/..%2Fp/join/..%2F..%2Fa%23b/";

describe("ProjectMemberService invitations", () => {
  it("encodes the path when reading and answering an invitation", async () => {
    const service = new ProjectMemberService();
    const get = vi.spyOn(service, "get").mockResolvedValue({ data: {} } as never);
    const post = vi.spyOn(service, "post").mockResolvedValue({ data: {} } as never);
    await service.getProjectInvitation(LINK);
    await service.answerProjectInvitation(LINK, { accepted: true, token: "t1" });
    expect(get).toHaveBeenCalledWith(ENCODED);
    expect(post).toHaveBeenCalledWith(ENCODED, { accepted: true, token: "t1" });
  });

  it("rejects with the request error when reading and with the answer when joining", async () => {
    const service = new ProjectMemberService();
    const error = { response: { status: 403, data: { code: "sender_cannot_invite" } } };
    vi.spyOn(service, "get").mockRejectedValue(error);
    vi.spyOn(service, "post").mockRejectedValue(error);
    await expect(service.getProjectInvitation(LINK)).rejects.toBe(error);
    await expect(service.answerProjectInvitation(LINK, { accepted: true, token: "t1" })).rejects.toBe(
      error.response.data
    );
  });
});
