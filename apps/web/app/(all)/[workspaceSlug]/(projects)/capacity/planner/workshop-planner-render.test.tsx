/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Page from "./page";

const state = vi.hoisted(() => ({
  data: {} as Record<string, unknown>,
  canPlan: true,
  featureEnabled: true,
  locale: "en",
}));
vi.mock("swr", () => ({ default: () => ({ data: { results: [] }, mutate: async () => {} }), mutate: async () => {} }));
vi.mock("swr/infinite", () => ({
  default: () => ({
    data: [{ results: [], count: 0, next_offset: null }],
    size: 1,
    setSize: async () => [],
    mutate: async () => [],
  }),
}));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { is_google_calendar_capacity_enabled: state.featureEnabled } }),
}));
vi.mock("@/hooks/store/user", () => ({
  useUser: () => ({ data: { user_timezone: "Europe/Warsaw" } }),
  useUserPermissions: () => ({ allowPermissions: () => state.canPlan }),
}));
// English strings, so the assertions read as the page does.
vi.mock("@plane/i18n", async () => {
  const { englishT } = await import("../shared/english.testing");
  return { useTranslation: () => ({ t: englishT, currentLocale: state.locale }) };
});
vi.mock("@plane/blocks/dialog", () => ({ ConfirmDialog: () => null }));
vi.mock("../shared/use-capacity-data", () => ({ useCapacityData: () => state.data }));
vi.mock("../shared/week-stepper", () => ({ WeekStepper: () => null }));
vi.mock("@plane/blocks/spinner", () => ({ Spinner: () => <p>Loading</p> }));
vi.mock("@makeplane/propel/components/dialog", () => ({
  Dialog: () => null,
  DialogActions: () => null,
  DialogBody: () => null,
  DialogContent: () => null,
  DialogDescription: () => null,
  DialogHeader: () => null,
  DialogHeading: () => null,
  DialogMain: () => null,
  DialogTitle: () => null,
}));
vi.mock("./create-workshop", () => ({ CreateWorkshop: () => null }));
vi.mock("@/components/core/page-title", () => ({ PageHead: () => null }));
vi.mock("@/components/auth-screens/not-authorized-view", () => ({
  NotAuthorizedView: ({ section }: { section: string }) => <p>Not authorized: {section}</p>,
}));
vi.mock("@makeplane/propel/components/button", () => ({
  Button: ({ label, disabled }: { label: string; disabled?: boolean }) => <button disabled={disabled}>{label}</button>,
}));

const from = new Date(2099, 8, 7);
const to = new Date(2099, 8, 14);
const capacity = {
  from: from.toISOString(),
  to: to.toISOString(),
  trainers: [
    {
      trainer_id: "trainer",
      display_name: "Trainer",
      timezone: "Europe/Warsaw",
      availability_status: "fresh",
      intervals: [
        { start: new Date(2099, 8, 7, 9).toISOString(), end: new Date(2099, 8, 7, 12).toISOString(), kind: "working" },
      ],
    },
  ],
};
const render = () =>
  renderToStaticMarkup(<Page {...({ params: { workspaceSlug: "workspace" } } as Parameters<typeof Page>[0])} />);

beforeEach(() => {
  state.canPlan = true;
  state.featureEnabled = true;
  state.locale = "en";
  state.data = {
    capacity,
    capacityLoading: false,
    trainersLoading: false,
    weekStart: from,
    weekEnd: to,
    setWeekStart: vi.fn(),
    mutateTrainers: vi.fn(),
    refreshCapacity: vi.fn(),
  };
});

describe("planner availability states", () => {
  it("shows the required complete block and the longest actual opening", () => {
    const html = render();
    expect(html).toContain("4h");
    expect(html).toContain("longest free opening is 3h");
    expect(html).toContain("New plan");
    // Pluralised, not "1 options".
    expect(html).toMatch(/\d+ options?</);
  });

  it("tells a guest the planner is not theirs instead of loading it", () => {
    state.canPlan = false;
    const html = render();
    expect(html).toContain("Not authorized: general");
    expect(html).not.toContain("New plan");
  });

  it("is not offered while the capacity feature is off", () => {
    state.featureEnabled = false;
    const html = render();
    expect(html).toContain("Not authorized: general");
    expect(html).not.toContain("New plan");
  });

  it("names an unreadable calendar instead of offering its booking hours", () => {
    state.data.capacity = {
      ...capacity,
      trainers: [{ ...capacity.trainers[0], availability_status: "not_connected" }],
    };
    const html = render();

    expect(html).toContain("Trainer (Calendar not connected)");
    expect(html).toContain("No selected trainer has a calendar Hangar can read");
    // The free 09:00-12:00 morning in the fixture must not become a card.
    expect(html).not.toContain("longest free opening");
  });

  it("does not report no slots while previous-week data is retained", () => {
    state.data.weekStart = new Date(2099, 8, 14);
    state.data.weekEnd = new Date(2099, 8, 21);
    state.data.capacityLoading = true;
    const html = render();
    expect(html).toContain("Loading availability for this week");
    expect(html).not.toContain("No matching time this week");
    expect(html).not.toContain("Save plan &amp; hold");
  });

  it.each(["capacityError", "trainersError"])("distinguishes %s from an empty roster", (key) => {
    state.data.capacity = undefined;
    state.data[key] = new Error("Service unavailable");
    const html = render();
    expect(html).toContain("Availability could not be loaded");
    expect(html).toContain("Service unavailable");
    expect(html).not.toContain("No trainers to plan around");
  });

  it("waits for trainer loading before showing an empty roster", () => {
    state.data.capacity = undefined;
    state.data.trainersLoading = true;
    const html = render();
    expect(html).toContain("Loading");
    expect(html).not.toContain("No trainers to plan around");
  });
});

describe("planner dates", () => {
  it("name the day in the app language, not the browser's", () => {
    // A working day long enough for the 4h default, so there is a slot to head.
    state.data.capacity = {
      ...capacity,
      trainers: [
        {
          ...capacity.trainers[0],
          intervals: [
            {
              start: new Date(2099, 8, 7, 8).toISOString(),
              end: new Date(2099, 8, 7, 17).toISOString(),
              kind: "working",
            },
          ],
        },
      ],
    };
    expect(render()).toContain("Monday, September 7");
    state.locale = "pl";
    const html = render();
    expect(html).toContain("poniedziałek, 7 września");
    expect(html).not.toContain("Monday, September 7");
  });
});
