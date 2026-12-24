// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { TWorkshopSchedule } from "@/services/capacity.service";
import { WorkshopScheduleProperty } from "./workshop-schedule";

const state = vi.hoisted(() => ({ data: undefined as TWorkshopSchedule | null | undefined, locale: "en" }));

vi.mock("swr", () => ({ default: () => ({ data: state.data }) }));
vi.mock("@/services/capacity.service", () => ({
  CapacityService: class {
    getWorkshopSchedule = vi.fn();
  },
}));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: { count?: number }) =>
      key === "workshop_planner.schedule_property.sessions" ? `${params?.count} sessions` : key,
    currentLocale: state.locale,
  }),
}));
vi.mock("@/app/(all)/[workspaceSlug]/(projects)/capacity/shared/viewer-timezone", () => ({
  useViewerTimezone: () => "UTC",
}));
vi.mock("@/plane-web/hooks/use-issue-types", () => ({
  useIssueTypes: () => ({ getTypeById: () => ({ system_key: "workshop" }) }),
}));

const session = (position: number, starts: string, ends: string) => ({
  id: `s${position}`,
  position,
  starts_at: starts,
  ends_at: ends,
  trainer_ids: [],
});

const renderProperty = () =>
  render(<WorkshopScheduleProperty workspaceSlug="ws" projectId="p" issueId="i" issueTypeId="t" assigneeIds={[]} />);

afterEach(() => {
  cleanup();
  state.data = undefined;
  state.locale = "en";
});

describe("WorkshopScheduleProperty", () => {
  it("wraps the summary instead of truncating it, breaking only before the date span", () => {
    state.data = {
      sessions: [
        session(0, "2027-01-16T09:00:00Z", "2027-01-16T13:00:00Z"),
        session(1, "2027-01-17T09:00:00Z", "2027-01-17T13:00:00Z"),
        session(2, "2027-01-18T09:00:00Z", "2027-01-18T13:00:00Z"),
      ],
    } as unknown as TWorkshopSchedule;
    renderProperty();

    const button = screen.getByRole("button");
    const span = new Date("2027-01-16T12:00:00Z").toLocaleDateString(undefined, {
      day: "numeric",
      month: "short",
      timeZone: "UTC",
    });
    expect(button.textContent).toMatch(new RegExp(`^3 sessions · ${span} – `));
    expect(button.className).not.toMatch(/\btruncate\b/);
    expect(button.className).toMatch(/\bwhitespace-normal\b/);

    const dates = screen.getByText(new RegExp(`^${span} – `));
    expect(dates.tagName).toBe("SPAN");
    expect(dates.className).toMatch(/\bwhitespace-nowrap\b/);
  });

  it("says the workshop is not scheduled when it has no sessions", () => {
    state.data = null;
    renderProperty();

    expect(screen.getByRole("button").textContent).toBe("workshop_planner.schedule_property.not_scheduled");
  });
});

describe("WorkshopScheduleProperty dates", () => {
  it("names the dates in the app language, not the browser's", () => {
    state.locale = "pl";
    state.data = {
      sessions: [
        session(0, "2027-01-16T09:00:00Z", "2027-01-16T13:00:00Z"),
        session(1, "2027-01-18T09:00:00Z", "2027-01-18T13:00:00Z"),
      ],
    } as unknown as TWorkshopSchedule;
    renderProperty();

    expect(screen.getByText("16 sty – 18 sty").className).toMatch(/\bwhitespace-nowrap\b/);
  });
});
