/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";

import { getInvitationPathParams } from "./workspace-invitation";

const ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6";

describe("getInvitationPathParams", () => {
  it("accepts a workspace slug and a UUID", () => {
    expect(getInvitationPathParams("acme", ID)).toEqual({ slug: "acme", invitationId: ID });
    expect(getInvitationPathParams("zespół_2-b", ID.toUpperCase())).toEqual({
      slug: "zespół_2-b",
      invitationId: ID.toUpperCase(),
    });
  });

  it.each([
    ["../users/me", ID],
    ["acme/projects", ID],
    ["acme?x=1", ID],
    ["acme#x", ID],
    ["%2e%2e", ID],
    ["", ID],
    [null, ID],
    ["acme", "../../users/me"],
    ["acme", `${ID}/../x`],
    ["acme", `${ID}/`],
    ["acme", "not-a-uuid"],
    ["acme", ""],
    ["acme", null],
    [undefined, undefined],
  ])("refuses slug %j with id %j", (slug, invitationId) => {
    expect(getInvitationPathParams(slug, invitationId)).toBeUndefined();
  });
});
