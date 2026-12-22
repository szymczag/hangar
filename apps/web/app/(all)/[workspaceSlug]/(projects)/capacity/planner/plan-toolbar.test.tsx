// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { TWorkshopPlanDraft } from "@/services/capacity.service";
import { PlanToolbar } from "./plan-toolbar";

vi.mock("../shared/viewer-timezone", () => ({ useViewerTimezone: () => "UTC" }));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
  }),
}));
vi.mock("react-router", () => ({
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => <a href={to}>{children}</a>,
}));

const draft = (patch: Partial<TWorkshopPlanDraft> = {}): TWorkshopPlanDraft => ({
  id: "d1",
  revision: 1,
  title: "NetSec",
  duration_minutes: 240,
  preparation_minutes: 0,
  travel_before_minutes: 0,
  travel_after_minutes: 0,
  trainer_ids: [],
  issue_id: "i1",
  updated_at: "2026-03-10T09:00:00Z",
  hold: null,
  issue: { id: "i1", name: "NetSec", sequence_id: 14, project_id: "p1", project_identifier: "TRN" },
  ...patch,
});

const toolbar = (props: Partial<React.ComponentProps<typeof PlanToolbar>> = {}) => {
  const handlers = { onSave: vi.fn(), onSelect: vi.fn(), onDelete: vi.fn(), onRetry: vi.fn(), onLoadMore: vi.fn() };
  render(
    <PlanToolbar
      workspaceSlug="acme"
      drafts={[draft()]}
      currentId={null}
      dirty={false}
      busy={false}
      canSave
      {...handlers}
      {...props}
    />
  );
  return handlers;
};

const openList = () => fireEvent.click(screen.getByRole("button", { name: "Saved plans" }));

afterEach(cleanup);

describe("plan toolbar", () => {
  it("links each saved plan to its work item", () => {
    toolbar();
    openList();
    const link = screen.getByText('workshop_planner.open_work_item {"identifier":"TRN-14"}');
    expect(link.getAttribute("href")).toBe("/acme/browse/TRN-14/");
  });

  it("selects a saved plan", () => {
    const handlers = toolbar();
    openList();
    fireEvent.click(screen.getByRole("button", { name: /NetSec · TRN-14/ }));
    expect(handlers.onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: "d1" }));
  });

  it("shows a failed load as an error with retry, not as no plans", () => {
    const handlers = toolbar({ drafts: [], loadError: true });
    openList();
    expect(screen.getByRole("alert").textContent).toContain("workshop_planner.plans.load_failed");
    expect(screen.queryByText("No saved plans yet.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.retry" }));
    expect(handlers.onRetry).toHaveBeenCalled();
  });

  it("says there are no plans when there are none", () => {
    toolbar({ drafts: [] });
    openList();
    expect(screen.getByText("No saved plans yet.")).toBeTruthy();
  });

  it("loads the next page on request", () => {
    const handlers = toolbar({ hasMore: true });
    openList();
    fireEvent.click(screen.getByRole("button", { name: "workshop_planner.plans.load_more" }));
    expect(handlers.onLoadMore).toHaveBeenCalled();
  });

  it("offers no next page on the last one", () => {
    toolbar({ hasMore: false });
    openList();
    expect(screen.queryByRole("button", { name: "workshop_planner.plans.load_more" })).toBeNull();
  });

  it("hands deleting to the planner, which asks first", () => {
    const handlers = toolbar({ currentId: "d1" });
    fireEvent.click(screen.getByRole("button", { name: "Delete plan" }));
    expect(handlers.onDelete).toHaveBeenCalledTimes(1);
  });

  it("saves only a changed plan", () => {
    toolbar({ dirty: false });
    expect((screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
