/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it, vi } from "vitest";
import { navigateToSignIn } from "./sign-in-navigation";

const path = "/?next_path=/issues/abc?board=kanban";
const href = "/spaces/?next_path=/issues/abc?board=kanban";

describe("navigateToSignIn", () => {
  it("navigates inside the app when the board is not framed", () => {
    const push = vi.fn();
    const open = vi.fn();
    navigateToSignIn({ path, href, framed: false, push, open });
    expect(push).toHaveBeenCalledWith(path);
    expect(open).not.toHaveBeenCalled();
  });

  it("opens sign-in outside the frame, without opener or referrer, when framed", () => {
    const push = vi.fn();
    const open = vi.fn();
    navigateToSignIn({ path, href, framed: true, push, open });
    expect(push).not.toHaveBeenCalled();
    expect(open).toHaveBeenCalledWith(href, "_blank", "noopener,noreferrer");
  });
});
