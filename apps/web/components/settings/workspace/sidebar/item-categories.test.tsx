// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WorkspaceSettingsSidebarItemCategories } from "./item-categories";

const state = vi.hoisted(() => ({ config: {} as Record<string, boolean> }));
vi.mock("react-router", () => ({ useParams: () => ({ workspaceSlug: "acme" }) }));
vi.mock("next/navigation", () => ({ usePathname: () => "/acme/settings/" }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/use-instance", () => ({ useInstance: () => ({ config: state.config }) }));
vi.mock("@/hooks/store/user", () => ({ useUserPermissions: () => ({ allowPermissions: () => true }) }));
vi.mock("@/components/settings/sidebar/item", () => ({
  SettingsSidebarItem: ({ label }: { label: string }) => <span>{label}</span>,
}));
vi.mock("@/components/settings/sidebar/section-heading", () => ({
  SettingsSidebarSectionHeading: ({ children }: { children: React.ReactNode }) => <h3>{children}</h3>,
}));
vi.mock("./item-icon", () => ({ WORKSPACE_SETTINGS_ICONS: {} }));

const CHECKLISTS = "workspace_settings.settings.workshop_templates.title";

afterEach(cleanup);

describe("workspace settings sidebar", () => {
  it("hides the Workshop checklists link while the capacity feature is off", () => {
    state.config = { is_google_calendar_capacity_enabled: false };
    render(<WorkspaceSettingsSidebarItemCategories />);
    expect(screen.queryByText(CHECKLISTS)).toBeNull();
  });

  it("shows the Workshop checklists link while the capacity feature is on", () => {
    state.config = { is_google_calendar_capacity_enabled: true };
    render(<WorkspaceSettingsSidebarItemCategories />);
    expect(screen.getByText(CHECKLISTS)).toBeTruthy();
  });
});
