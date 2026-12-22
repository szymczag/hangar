/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { EUserWorkspaceRoles } from "@plane/types";
import type { TPowerKContext } from "@/components/power-k/core/types";
import { usePowerKNavigationCommands } from "./root";

const state = vi.hoisted(() => ({ enabled: true as boolean | undefined, role: 15 }));
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({
    data: { id: "user" },
    permission: { allowPermissions: (roles: number[]) => roles.includes(state.role) },
  }),
}));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ getPartialProjectById: () => undefined }) }));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { is_google_calendar_capacity_enabled: state.enabled } }),
}));

const context = (params: Record<string, string> = { workspaceSlug: "acme" }) => {
  const push = vi.fn();
  return { ctx: { params, router: { push } } as unknown as TPowerKContext, push };
};
// The hook only reads store hooks, which are mocked, so it can be called directly.
const command = () => {
  const found = usePowerKNavigationCommands().find((entry) => entry.id === "nav_workshop_planner");
  if (!found) throw new Error("no Workshop planner command");
  return found;
};

beforeEach(() => {
  state.enabled = true;
  state.role = EUserWorkspaceRoles.MEMBER;
});

describe("Workshop planner command", () => {
  it.each([EUserWorkspaceRoles.ADMIN, EUserWorkspaceRoles.MEMBER])("is offered to workspace role %s", (role) => {
    state.role = role;
    const { ctx } = context();
    expect(command().isVisible(ctx)).toBe(true);
    expect(command().isEnabled(ctx)).toBe(true);
    expect(command().i18n_title).toBe("workshop_planner.command_palette.open_planner");
  });

  it("is not offered to a guest", () => {
    state.role = EUserWorkspaceRoles.GUEST;
    const { ctx } = context();
    expect(command().isVisible(ctx)).toBe(false);
    expect(command().isEnabled(ctx)).toBe(false);
  });

  it.each([false, undefined])("is not offered when capacity is %s", (enabled) => {
    state.enabled = enabled;
    const { ctx } = context();
    expect(command().isVisible(ctx)).toBe(false);
    expect(command().isEnabled(ctx)).toBe(false);
  });

  it("is not offered outside a workspace", () => {
    const { ctx } = context({});
    expect(command().isVisible(ctx)).toBe(false);
  });

  it("opens the planner of the current workspace", () => {
    const { ctx, push } = context();
    const entry = command();
    if (entry.type !== "action") throw new Error("expected an action");
    entry.action(ctx);
    expect(push).toHaveBeenCalledWith("/acme/capacity/planner");
  });
});
