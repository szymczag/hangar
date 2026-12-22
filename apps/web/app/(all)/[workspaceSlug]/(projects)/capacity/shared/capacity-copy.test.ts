/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import en from "../../../../../../../../packages/i18n/src/locales/en/workspace.json";
import type { TCapacityInterval, TTrainerProfile } from "@/services/capacity.service";
import { DAY_LABEL_KEYS, availabilityLabel, bookingHoursSummary } from "./capacity-format.utils";
import { CAPACITY_LAYER_LABEL_KEYS, translatedIntervalLabel } from "./capacity-timeline.utils";

/** The English catalogue, with simple `{name}` arguments filled in. */
function t(key: string, params: Record<string, unknown> = {}) {
  let value: unknown = en;
  for (const part of key.split(".")) value = (value as Record<string, unknown> | undefined)?.[part];
  if (typeof value !== "string") throw new Error(`missing key ${key}`);
  return value.replace(/\{(\w+)\}/g, (_, name: string) => String(params[name]));
}

describe("translated capacity copy", () => {
  it("names every availability status, and quotes a code it has no words for", () => {
    const labels: Record<string, string> = {
      fresh: "Live availability",
      stale: "Last known availability",
      reauthentication_required: "Reconnect Google",
      rate_limited: "Google rate limited",
      provider_unavailable: "Google unavailable",
      connected: "Google connected",
      not_connected: "Calendar not connected",
      no_calendars_selected: "Choose calendars",
      reauthorization_required: "Reconnect Google",
      revoked: "Google access revoked",
      not_configured: "Google not configured",
      consent_required: "Training access not granted",
      quota_exceeded: "Availability unknown (quota_exceeded)",
    };
    for (const [status, label] of Object.entries(labels)) expect(availabilityLabel(status, t)).toBe(label);
  });

  it("labels intervals, layers and days", () => {
    const intervals = [
      [{ kind: "working", start: "", end: "" }, "Working hours"],
      [{ kind: "google_busy", start: "", end: "" }, "Busy — Google Calendar"],
      [{ kind: "google_training", start: "", end: "", summary: "Network security" }, "Training: Network security"],
      [{ kind: "google_training", start: "", end: "", summary: null }, "Training invitation"],
      [{ kind: "workshop_hold", start: "", end: "" }, "Workshop planning hold"],
      [{ kind: "workshop", start: "", end: "", work_item: { name: "Onboarding" } }, "Workshop: Onboarding"],
      [{ kind: "workshop", start: "", end: "" }, "Workshop (details restricted)"],
    ] as unknown as Array<[TCapacityInterval, string]>;
    for (const [interval, label] of intervals) expect(translatedIntervalLabel(interval, t)).toBe(label);
    const layers: Record<TCapacityInterval["kind"], string> = {
      working: "Working hours",
      google_busy: "Google busy",
      google_training: "Training",
      workshop_hold: "Reservations",
      workshop: "Workshops",
    };
    for (const [kind, label] of Object.entries(layers))
      expect(t(CAPACITY_LAYER_LABEL_KEYS[kind as TCapacityInterval["kind"]])).toBe(label);
    expect(DAY_LABEL_KEYS.map((key) => t(key))).toEqual(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]);
  });

  it("summarizes booking hours with translated day names", () => {
    const profile = {
      weekly_schedule: {
        mon: [{ start: "09:00", end: "17:00" }],
        tue: [{ start: "09:00", end: "17:00" }],
        wed: [{ start: "09:00", end: "17:00" }],
        sat: [{ start: "10:00", end: "12:00" }],
      },
    } as unknown as TTrainerProfile;
    expect(bookingHoursSummary(profile, t)).toBe("Mon–Wed 09:00–17:00 · Sat 10:00–12:00");
    expect(bookingHoursSummary({ weekly_schedule: {} } as unknown as TTrainerProfile, t)).toBe("No booking hours");
  });
});
