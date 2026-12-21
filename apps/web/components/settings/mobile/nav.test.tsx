// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The phone settings menu closed only on a click outside it, so choosing an
 * item navigated and left the menu open over the new page. It must close when
 * an item is chosen, including the current page, and when the route changes.
 */

import React from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  pathname: "/acme/settings/",
  sidebarCollapsed: false,
  toggleSidebar: vi.fn(),
}));

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("next/navigation", () => ({ usePathname: () => state.pathname }));
vi.mock("@plane/hooks", () => ({ useOutsideClickDetector: () => undefined }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/user", () => ({
  useUserSettings: () => ({ sidebarCollapsed: state.sidebarCollapsed, toggleSidebar: state.toggleSidebar }),
}));

import { SettingsMobileNav } from "./nav";

function Menu() {
  return <a href="/acme/settings/members/">Members</a>;
}

describe("SettingsMobileNav", () => {
  beforeEach(() => {
    state.pathname = "/acme/settings/";
    state.sidebarCollapsed = false;
    state.toggleSidebar = vi.fn();
  });
  afterEach(cleanup);

  it("closes the menu when an item is chosen", () => {
    render(<SettingsMobileNav hamburgerContent={Menu} activePath="general" />);
    state.toggleSidebar.mockClear();
    fireEvent.click(screen.getByText("Members"));
    expect(state.toggleSidebar).toHaveBeenCalledWith(true);
  });

  it("closes the menu when the route changes", () => {
    const view = render(<SettingsMobileNav hamburgerContent={Menu} activePath="general" />);
    state.toggleSidebar.mockClear();
    state.pathname = "/acme/settings/members/";
    act(() => view.rerender(<SettingsMobileNav hamburgerContent={Menu} activePath="members" />));
    expect(state.toggleSidebar).toHaveBeenCalledWith(true);
  });

  it("keeps the menu as it is while the route stays the same", () => {
    const view = render(<SettingsMobileNav hamburgerContent={Menu} activePath="general" />);
    state.toggleSidebar.mockClear();
    act(() => view.rerender(<SettingsMobileNav hamburgerContent={Menu} activePath="general" />));
    expect(state.toggleSidebar).not.toHaveBeenCalled();
  });
});
