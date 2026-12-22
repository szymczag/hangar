/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { EUserWorkspaceRoles } from "@plane/types";

const state = vi.hoisted(() => ({ enabled: undefined as boolean | undefined, role: 20 }));
vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("next/navigation", () => ({
  useParams: () => ({ workspaceSlug: "test-workspace" }),
  usePathname: () => "/test-workspace/capacity/",
}));
vi.mock("next/link", () => ({
  default: ({ children, ...props }: React.PropsWithChildren<React.ComponentProps<"a">>) => <a {...props}>{children}</a>,
}));
vi.mock("@plane/constants", () => ({
  WORKSPACE_SIDEBAR_DYNAMIC_NAVIGATION_ITEMS_LINKS: [],
  WORKSPACE_SIDEBAR_STATIC_NAVIGATION_ITEMS: {},
  WORKSPACE_SIDEBAR_STATIC_NAVIGATION_ITEMS_LINKS: [],
  WORKSPACE_SIDEBAR_STATIC_PINNED_NAVIGATION_ITEMS_LINKS: [],
  EUserPermissionsLevel: { WORKSPACE: "WORKSPACE" },
}));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@plane/utils", () => ({
  cn: () => "",
  // The real helper's result for the paths used here: segments joined, trailing slash kept.
  joinUrlPath: (...parts: string[]) => `/${parts.map((part) => part.replace(/^\/+|\/+$/g, "")).join("/")}/`,
}));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { is_google_calendar_capacity_enabled: state.enabled } }),
}));
vi.mock("@/hooks/store/use-app-theme", () => ({ useAppTheme: () => ({}) }));
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({ data: { id: "user" } }),
  useUserPermissions: () => ({ allowPermissions: (roles: number[]) => roles.includes(state.role) }),
}));
vi.mock("@/hooks/use-local-storage", () => ({ default: () => ({ storedValue: true }) }));
vi.mock("@/hooks/use-navigation-preferences", () => ({
  usePersonalNavigationPreferences: () => ({ preferences: { items: {} } }),
  // Nothing pinned: the capacity items are shown without a server preference.
  useWorkspaceNavigationPreferences: () => ({ preferences: { items: {} }, isWorkspaceItemPinned: () => false }),
}));

import { SidebarMenuItems } from "./sidebar-menu-items";

describe("capacity links in the active workspace menu", () => {
  it.each([EUserWorkspaceRoles.MEMBER, EUserWorkspaceRoles.ADMIN])(
    "shows all capacity destinations for workspace role %s",
    (role) => {
      state.enabled = true;
      state.role = role;
      const html = renderToStaticMarkup(<SidebarMenuItems />);
      for (const [suffix, label] of [
        ["", "workshop_planner.sidebar.my_capacity"],
        ["team/", "workshop_planner.sidebar.team_capacity"],
        ["planner/", "workshop_planner.sidebar.planner"],
        ["reports/", "workshop_planner.sidebar.reports"],
      ]) {
        expect(html).toContain(`href="/test-workspace/capacity/${suffix}"`);
        expect(html).toContain(label);
        expect(html).not.toContain("sidebar.pro");
      }
    }
  );

  it("offers the calendar import to an administrator only", () => {
    // The listing behind it carries calendar titles, which the rest of the
    // product deliberately does not show.
    state.enabled = true;

    state.role = EUserWorkspaceRoles.ADMIN;
    expect(renderToStaticMarkup(<SidebarMenuItems />)).toContain('href="/test-workspace/capacity/imports/"');

    state.role = EUserWorkspaceRoles.MEMBER;
    expect(renderToStaticMarkup(<SidebarMenuItems />)).not.toContain("/capacity/imports/");
  });

  it.each([false, undefined])("hides capacity when the feature flag is %s", (enabled) => {
    state.enabled = enabled;
    state.role = EUserWorkspaceRoles.ADMIN;
    expect(renderToStaticMarkup(<SidebarMenuItems />)).not.toContain("/capacity/");
  });

  it.each([EUserWorkspaceRoles.GUEST])("hides capacity from workspace role %s", (role) => {
    state.enabled = true;
    state.role = role;
    expect(renderToStaticMarkup(<SidebarMenuItems />)).not.toContain("/capacity/");
  });

  it("marks only the capacity page on screen as current", () => {
    // usePathname is /test-workspace/capacity/: My capacity, not every page below it.
    state.enabled = true;
    state.role = EUserWorkspaceRoles.ADMIN;
    const html = renderToStaticMarkup(<SidebarMenuItems />);
    expect(html.match(/aria-current="page"/g)).toHaveLength(1);
    expect(html).toMatch(
      /href="\/test-workspace\/capacity\/"[^>]*aria-current="page"|aria-current="page"[^>]*href="\/test-workspace\/capacity\/"/
    );
  });
});
