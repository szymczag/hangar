/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { IIssueActivity } from "@plane/types";

vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "vr" }) }));
vi.mock("@/hooks/store/use-label", () => ({ useLabel: () => ({}) }));
vi.mock("@/hooks/use-platform-os", () => ({ usePlatformOS: () => ({ isMobile: false }) }));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, values: Record<string, string> = {}) =>
      `${key}(${Object.entries(values)
        .map(([name, value]) => `${name}=${value}`)
        .join(";")})`,
  }),
}));

import { ActivityIcon, ActivityMessage } from "@/components/core/activity";
import { WorkshopScheduleActivityMessage } from "./activity-message";

const BEFORE = "2027-01-12 09:00–17:00 (Europe/Warsaw)";
const AFTER = "2027-01-19 09:00–17:00 (Europe/Warsaw)";

const scheduleRow = (overrides: Partial<IIssueActivity>) =>
  ({
    id: "activity",
    field: "workshop_schedule",
    verb: "updated",
    old_value: BEFORE,
    new_value: AFTER,
    actor_detail: { id: "olga", display_name: "olga" },
    workspace_detail: { slug: "vr" },
    ...overrides,
  }) as unknown as IIssueActivity;

describe("WorkshopScheduleActivityMessage", () => {
  it("says whether the workshop was scheduled, moved or unscheduled, with the sessions", () => {
    expect(renderToStaticMarkup(<WorkshopScheduleActivityMessage verb="created" oldValue="" newValue={AFTER} />)).toBe(
      `workshop_planner.activity.scheduled(sessions=${AFTER})`
    );
    expect(
      renderToStaticMarkup(<WorkshopScheduleActivityMessage verb="updated" oldValue={BEFORE} newValue={AFTER} />)
    ).toBe(`workshop_planner.activity.rescheduled(from=${BEFORE};to=${AFTER})`);
    expect(renderToStaticMarkup(<WorkshopScheduleActivityMessage verb="deleted" oldValue={BEFORE} newValue="" />)).toBe(
      `workshop_planner.activity.unscheduled(sessions=${BEFORE})`
    );
  });
});

describe("ActivityMessage for a workshop schedule row", () => {
  it("reads like the work item feed", () => {
    expect(renderToStaticMarkup(<ActivityMessage activity={scheduleRow({})} />)).toBe(
      `workshop_planner.activity.rescheduled(from=${BEFORE};to=${AFTER})`
    );
  });

  it("has an icon", () => {
    expect(renderToStaticMarkup(<ActivityIcon activity={scheduleRow({})} />)).toContain("<svg");
  });
});
