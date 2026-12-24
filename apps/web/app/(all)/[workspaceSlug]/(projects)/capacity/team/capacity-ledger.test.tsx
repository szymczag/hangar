/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TZDate } from "@date-fns/tz";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TTrainerCapacity, TTrainerProfile } from "@/services/capacity.service";
import type { useCapacityData } from "../shared/use-capacity-data";
import { CapacityLedger } from "./capacity-ledger";

vi.mock("@plane/i18n", async () => {
  const { englishT } = await import("../shared/english.testing");
  return { useTranslation: () => ({ t: englishT, currentLocale: "en" }) };
});
vi.mock("@/hooks/store/user", () => ({ useUser: () => ({ data: { user_timezone: "UTC" } }) }));
vi.mock("@plane/blocks/spinner", () => ({ Spinner: () => <p>Loading</p> }));

type TData = ReturnType<typeof useCapacityData>;

const at = (hour: number, minute = 0) => new Date(Date.UTC(2026, 11, 22, hour, minute)).toISOString();

const trainer = (id: string, overrides: Partial<TTrainerCapacity> = {}): TTrainerCapacity => ({
  trainer_id: id,
  display_name: `Trainer ${id}`,
  timezone: "Europe/Warsaw",
  connection_status: "connected",
  availability_status: "fresh",
  working_minutes: 0,
  google_busy_minutes: 0,
  workshop_minutes: 0,
  hold_minutes: 0,
  unavailable_minutes: 0,
  available_minutes: 0,
  intervals: [],
  conflicts: [],
  ...overrides,
});

// Tuesday 22 December: 8h working, 1h Google busy, 1h workshop, 1h hold, one conflict.
const busy = trainer("a", {
  intervals: [
    { start: at(8), end: at(16), kind: "working" },
    { start: at(10), end: at(11), kind: "google_busy" },
    { start: at(13), end: at(14), kind: "workshop" },
    { start: at(14), end: at(15), kind: "workshop_hold" },
  ],
  conflicts: [{ start: at(13, 30), end: at(14), kind: "overlap" }],
});
const idle = trainer("b");

const profile = (status: TTrainerProfile["status"], userId = "b"): TTrainerProfile => ({
  id: "profile",
  user_id: userId,
  display_name: "Me",
  status,
  timezone: "UTC",
  weekly_schedule: {},
  schedule_revision: 1,
  connection_status: "connected",
});

let data: TData;
const render = (props: Partial<Parameters<typeof CapacityLedger>[0]> = {}) =>
  renderToStaticMarkup(
    <CapacityLedger
      data={data}
      isAdmin={false}
      ownProfile={null}
      onManageSchedule={() => {}}
      becomeTrainer={null}
      {...props}
    />
  );
const count = (html: string, text: string) => html.split(text).length - 1;

beforeEach(() => {
  // A Tuesday, so the ledger opens on the second weekday tab.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(Date.UTC(2026, 11, 22, 9)));
  data = {
    capacity: { from: at(0), to: at(0), trainers: [busy, idle] },
    capacityError: undefined,
    capacityLoading: false,
    trainerPage: { results: [], next_cursor: null },
    trainersLoading: false,
    weekStart: new TZDate(2026, 11, 21, "UTC"),
    setWeekStart: vi.fn(),
    trainerCursor: undefined,
    setTrainerCursor: vi.fn(),
    cursorHistory: [],
    setCursorHistory: vi.fn(),
    refreshCapacity: vi.fn(),
    weekEnd: new TZDate(2026, 11, 28, "UTC"),
  } as unknown as TData;
});

afterEach(() => {
  vi.useRealTimers();
});

describe("CapacityLedger", () => {
  it("shows a spinner while the first week loads", () => {
    data.capacity = undefined;
    data.capacityLoading = true;
    const html = render();
    expect(html).toContain("Loading");
    expect(html).not.toContain("No trainers yet");
    expect(html).toContain("Capacity ledger");
  });

  it("reports a failed first load with the error and a retry", () => {
    data.capacity = undefined;
    data.capacityError = new Error("Service unavailable");
    const html = render();
    expect(html).toContain('role="alert"');
    expect(html).toContain("Capacity could not be loaded");
    expect(html).toContain("Service unavailable");
    expect(html).toContain("Retry");
  });

  it("lays out each trainer's day in both the card and the table", () => {
    const html = render();
    expect(count(html, "Trainer a</h2>")).toBe(2);
    expect(count(html, "Trainer b</h2>")).toBe(2);
    expect(html).toContain("Tuesday, December 22");
    expect(count(html, "Live availability · Europe/Warsaw")).toBe(4);
    // 8h working minus 1h busy, 1h workshop and 1h hold.
    expect(html).toContain("5h free");
    expect(html).toContain("of 8h");
    expect(html).toContain("of 8h free");
    expect(html).toContain("08:00 AM–10:00 AM, 11:00 AM–01:00 PM, 03:00 PM–04:00 PM");
    expect(html).toContain("Google busy 1h");
    expect(html).toContain("Google 1h");
    expect(count(html, "Workshops 1h")).toBe(2);
    expect(count(html, "Holds 1h")).toBe(2);
    expect(count(html, "1 conflict")).toBeGreaterThanOrEqual(2);
    expect(html).toContain("No free time in booking hours");
    expect(html).toContain('aria-label="Timeline legend"');
    expect(html).toContain("Times shown in UTC");
    expect(html).not.toContain("Availability is being refreshed");
  });

  it("says a refresh failed while it keeps the last week on screen", () => {
    data.capacityError = new Error("Rate limited");
    const html = render();
    expect(html).toContain("Availability is being refreshed");
    expect(count(html, "Trainer a</h2>")).toBe(2);
  });

  it("offers schedule management to admins and to the trainer themself only", () => {
    expect(render()).not.toContain("Manage schedule");
    expect(count(render({ isAdmin: true }), "Manage schedule")).toBe(4);
    expect(count(render({ ownProfile: profile("active") }), "Manage schedule")).toBe(2);
  });

  it("invites a person without an active profile to become a trainer", () => {
    const becomeTrainer = { onClick: () => {}, busy: false };
    expect(render({ becomeTrainer })).toContain("Become a trainer");
    expect(render({ becomeTrainer, ownProfile: profile("suspended") })).toContain("Reactivate trainer");
    expect(render({ becomeTrainer, ownProfile: profile("active") })).not.toContain("Become a trainer");
    expect(render()).not.toContain("Become a trainer");
  });

  it("shows the empty roster with the invitation in the body as well", () => {
    data.capacity = { from: at(0), to: at(0), trainers: [] };
    const html = render({ becomeTrainer: { onClick: () => {}, busy: false } });
    expect(html).toContain("No trainers yet");
    expect(html).toContain("Opt in to start the workspace capacity ledger.");
    expect(count(html, "Become a trainer")).toBe(2);
  });

  it("pages trainers only when there is another page", () => {
    expect(render()).not.toContain("Next trainers");
    data.trainerPage = { results: [], next_cursor: "next" };
    const html = render();
    expect(html).toContain("Next trainers");
    expect(html).toContain("Previous trainers");
  });
});
