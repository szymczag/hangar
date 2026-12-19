/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { projectAnchorRedirectPath } from "./project-anchor-redirect";

const base = {
  workspaceSlug: "acme",
  projectId: "4f1c6a52-2b1f-4a43-9d3e-0e6f3c1b9a10",
  search: new URLSearchParams("board=kanban&peekId=42&other=x"),
  framed: false,
};

describe("projectAnchorRedirectPath", () => {
  it("sends a member to the board, keeping board and peekId", () => {
    expect(projectAnchorRedirectPath({ ...base, lookup: { ok: true, entityName: "project", anchor: "abc123" } })).toBe(
      "/issues/abc123?board=kanban&peekId=42"
    );
  });

  it("sends a visitor without a session to sign-in, coming back to the short link", () => {
    const path = projectAnchorRedirectPath({ ...base, lookup: { ok: false, status: 401 } });
    const url = new URL(path, "https://space.test");

    expect(url.pathname).toBe("/");
    const nextPath = url.searchParams.get("next_path");
    expect(nextPath).toBe(`/acme/${base.projectId}?board=kanban&peekId=42`);
  });

  it("does not send a framed page to sign-in", () => {
    expect(projectAnchorRedirectPath({ ...base, framed: true, lookup: { ok: false, status: 401 } })).toBe("/404");
  });

  it.each([404, 403, 500, undefined])("sends status %s to not found", (status) => {
    expect(projectAnchorRedirectPath({ ...base, lookup: { ok: false, status } })).toBe("/404");
  });

  it("sends a board that is not a project board to not found", () => {
    expect(projectAnchorRedirectPath({ ...base, lookup: { ok: true, entityName: "page", anchor: "abc123" } })).toBe(
      "/404"
    );
    expect(projectAnchorRedirectPath({ ...base, lookup: { ok: true, entityName: "project", anchor: undefined } })).toBe(
      "/404"
    );
  });

  it("drops query parameters other than board and peekId", () => {
    const path = projectAnchorRedirectPath({
      ...base,
      search: new URLSearchParams("next_path=//elsewhere"),
      lookup: { ok: false, status: 401 },
    });

    expect(new URL(path, "https://space.test").searchParams.get("next_path")).toBe(`/acme/${base.projectId}`);
  });
});
