// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The phone header of a project's work items shows the active layout's icon
 * on its layout button, as the cycle, module and view headers do; it used to
 * show only the chevron (FORK.md row 288).
 */

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EIssueLayoutTypes } from "@plane/types";

const filters = vi.hoisted(() => ({ layout: "kanban" as string | undefined }));

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme", projectId: "project-1" }) }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/components/analytics/work-items/modal", () => ({ WorkItemsModal: () => null }));
vi.mock("@/components/issues/issue-layouts/filters", async () => {
  const { MobileLayoutSelection } =
    await import("@/components/issues/issue-layouts/filters/header/mobile-layout-selection");
  return { MobileLayoutSelection, DisplayFiltersSelection: () => null, FiltersDropdown: () => null };
});
vi.mock("@/components/issues/issue-layouts/layout-icon", () => ({
  IssueLayoutIcon: ({ layout }: { layout: string }) => <span data-testid="layout-icon" data-layout={layout} />,
}));
vi.mock("@/hooks/store/use-issues", () => ({
  useIssues: () => ({
    issuesFilter: { issueFilters: { displayFilters: { layout: filters.layout } }, updateFilters: vi.fn() },
  }),
}));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ currentProjectDetails: undefined }) }));

import { ProjectIssuesMobileHeader } from "./mobile-header";

describe("ProjectIssuesMobileHeader", () => {
  afterEach(cleanup);

  it.each([EIssueLayoutTypes.LIST, EIssueLayoutTypes.KANBAN, EIssueLayoutTypes.CALENDAR])(
    "shows the %s layout's icon on the layout button",
    (layout) => {
      filters.layout = layout;
      render(<ProjectIssuesMobileHeader />);

      const trigger = screen.getByRole("button", { name: "common.layout" });
      const icon = trigger.querySelector('[data-testid="layout-icon"]');
      expect(icon?.getAttribute("data-layout")).toBe(layout);
    }
  );
});
