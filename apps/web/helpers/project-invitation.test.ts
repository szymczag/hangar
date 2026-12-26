/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";

import { getProjectInvitationLink } from "./project-invitation";

const ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6";
const PROJECT = "9b2f7c1e-0d3a-4f5b-8c6d-7e8f9a0b1c2d";
const VALID = { invitation_id: ID, slug: "acme", project_id: PROJECT, token: "t1" };

describe("getProjectInvitationLink", () => {
  it("reads the link of the email", () => {
    expect(getProjectInvitationLink(new URLSearchParams(VALID))).toEqual({
      slug: "acme",
      invitationId: ID,
      projectId: PROJECT,
      token: "t1",
    });
  });

  it.each([
    { slug: "../users/me" },
    { invitation_id: "../../users/me" },
    { project_id: "../../users/me" },
    { project_id: `${PROJECT}/../x` },
    { project_id: "" },
    { token: "" },
  ])("refuses a link with %j", (part) => {
    expect(getProjectInvitationLink(new URLSearchParams({ ...VALID, ...part }))).toBeUndefined();
  });

  it("refuses a link without a token, as the emails had before", () => {
    const { token: _, ...rest } = VALID;
    expect(getProjectInvitationLink(new URLSearchParams(rest))).toBeUndefined();
  });
});
