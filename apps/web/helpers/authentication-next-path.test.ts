// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * Moving between the auth screens keeps next_path. An invite link travels as
 * next_path, and its token is how an account that has not proved its address
 * accepts the invitation.
 */

import { afterEach, describe, expect, it } from "vitest";

import { withNextPath } from "./authentication.helper";

const invite = "/workspace-invitations/?invitation_id=i1&slug=acme&token=t1";

afterEach(() => window.history.replaceState(null, "", "/"));

describe("withNextPath", () => {
  it("leaves the link alone when the page has no next_path", () => {
    expect(withNextPath("/sign-up")).toBe("/sign-up");
  });

  it("carries next_path, query included, as one encoded value", () => {
    window.history.replaceState(null, "", `/?next_path=${encodeURIComponent(invite)}`);
    const href = withNextPath("/sign-up");
    expect(href).toBe(`/sign-up?next_path=${encodeURIComponent(invite)}`);
    expect(new URL(href, "http://localhost").searchParams.get("next_path")).toBe(invite);
  });

  it("appends to a link that already has a query", () => {
    window.history.replaceState(null, "", `/?next_path=${encodeURIComponent(invite)}`);
    expect(withNextPath("/sign-in?email=a%40b.test")).toBe(
      `/sign-in?email=a%40b.test&next_path=${encodeURIComponent(invite)}`
    );
  });
});
