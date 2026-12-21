// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The app sidebar starts collapsed on a phone: the sidebar's own content
 * collapses it below 768px. The resizable frame used to report its collapse
 * state back to the store on mount, and that report (open, before the store
 * knew a value) reopened the sidebar and saved "open" as the user's choice
 * (FORK.md row 288). At desktop width the saved choice still applies and
 * toggling still saves it.
 */

import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ThemeStore } from "@/store/theme.store";

const theme = vi.hoisted(() => ({ store: null as unknown }));

vi.mock("next/navigation", () => ({
  useParams: () => ({ workspaceSlug: "acme" }),
  usePathname: () => "/acme/projects/",
}));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/use-app-theme", () => ({ useAppTheme: () => theme.store }));
// The sidebar wrapper is real; its unrelated parts are stubs.
vi.mock("@/components/navigation/customize-navigation-dialog", () => ({ CustomizeNavigationDialog: () => null }));
vi.mock("@/components/workspace/edition-badge", () => ({ WorkspaceEditionBadge: () => null }));
vi.mock("@/components/sidebar/sidebar-toggle-button", () => ({ AppSidebarToggleButton: () => null }));
vi.mock("@makeplane/propel/components/scroll-area", () => ({
  ScrollArea: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("./extended-sidebar", () => ({ ExtendedAppSidebar: () => null }));
vi.mock("./sidebar", async () => {
  const { SidebarWrapper } = await import("@/components/sidebar/sidebar-wrapper");
  const { createPortal } = await import("react-dom");
  return {
    // A menu opened from the sidebar renders into a portal outside the sidebar's DOM.
    AppSidebar: () => (
      <SidebarWrapper title="Projects">
        {createPortal(<button type="button">Menu item</button>, document.body)}
      </SidebarWrapper>
    ),
  };
});

import { ProjectAppSidebar } from "./_sidebar";

const setWidth = (width: number) => {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: width });
};

const isSidebarCollapsed = (view: ReturnType<typeof render>) =>
  view.container.querySelector("#main-sidebar")?.getAttribute("aria-hidden") === "true";

describe("ProjectAppSidebar", () => {
  let store: ThemeStore;
  const initialWidth = window.innerWidth;

  beforeEach(() => {
    localStorage.clear();
    store = new ThemeStore();
    theme.store = store;
  });
  afterEach(() => {
    cleanup();
    setWidth(initialWidth);
  });

  it("starts collapsed on a phone and does not save the sidebar as open", async () => {
    setWidth(375);
    const view = render(<ProjectAppSidebar />);
    await act(async () => {});

    expect(store.sidebarCollapsed).toBe(true);
    expect(isSidebarCollapsed(view)).toBe(true);
    expect(localStorage.getItem("app_sidebar_collapsed")).not.toBe("false");
  });

  it("collapses on a phone when the user taps outside the open sidebar", async () => {
    setWidth(375);
    const view = render(<ProjectAppSidebar />);
    await act(async () => {});
    await act(async () => store.toggleSidebar(false));
    expect(isSidebarCollapsed(view)).toBe(false);

    await act(async () => {
      document.body.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    });

    expect(store.sidebarCollapsed).toBe(true);
    expect(isSidebarCollapsed(view)).toBe(true);
  });

  it("stays open on a phone when the user taps inside a portal opened from the sidebar", async () => {
    setWidth(375);
    const view = render(<ProjectAppSidebar />);
    await act(async () => {});
    await act(async () => store.toggleSidebar(false));

    const [item] = view.getAllByRole("button", { name: "Menu item", hidden: true });
    await act(async () => {
      item.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    });

    expect(store.sidebarCollapsed).toBe(false);
    expect(isSidebarCollapsed(view)).toBe(false);
  });

  it("keeps the saved collapse state at desktop width and saves a toggle", async () => {
    setWidth(1280);
    localStorage.setItem("app_sidebar_collapsed", "true");
    // As the store wrapper applies the saved value.
    store.toggleSidebar(true);
    const view = render(<ProjectAppSidebar />);
    await act(async () => {});

    expect(isSidebarCollapsed(view)).toBe(true);
    expect(localStorage.getItem("app_sidebar_collapsed")).toBe("true");

    await act(async () => store.toggleSidebar());
    expect(isSidebarCollapsed(view)).toBe(false);
    expect(localStorage.getItem("app_sidebar_collapsed")).toBe("false");

    await act(async () => store.toggleSidebar());
    expect(isSidebarCollapsed(view)).toBe(true);
    expect(localStorage.getItem("app_sidebar_collapsed")).toBe("true");
  });

  it("starts open at desktop width with nothing saved", async () => {
    setWidth(1280);
    const view = render(<ProjectAppSidebar />);
    await act(async () => {});

    expect(isSidebarCollapsed(view)).toBe(false);
  });
});
