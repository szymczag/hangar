/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import en from "../../../../../../../../packages/i18n/src/locales/en/workspace.json";
import type { TCapacityInterval, TTrainerProfile } from "@/services/capacity.service";
import {
  DAY_LABEL_KEYS,
  DAY_LABELS,
  availabilityCopy,
  availabilityLabel,
  bookingHoursSummary,
} from "./capacity-format.utils";
import {
  CAPACITY_LAYER_LABELS,
  CAPACITY_LAYER_LABEL_KEYS,
  intervalLabel,
  translatedIntervalLabel,
} from "./capacity-timeline.utils";

/** The English catalogue, with simple `{name}` arguments filled in. */
function t(key: string, params: Record<string, unknown> = {}) {
  let value: unknown = en;
  for (const part of key.split(".")) value = (value as Record<string, unknown> | undefined)?.[part];
  if (typeof value !== "string") throw new Error(`missing key ${key}`);
  return value.replace(/\{(\w+)\}/g, (_, name: string) => String(params[name]));
}

describe("translated capacity copy", () => {
  it("names every availability status as the English copy does", () => {
    const statuses = [
      "fresh",
      "stale",
      "reauthentication_required",
      "rate_limited",
      "provider_unavailable",
      "connected",
      "not_connected",
      "no_calendars_selected",
      "reauthorization_required",
      "revoked",
      "not_configured",
      "consent_required",
      "quota_exceeded",
    ];
    for (const status of statuses) expect(availabilityLabel(status, t)).toBe(availabilityCopy(status));
  });

  it("labels intervals and layers as the English copy does", () => {
    const intervals: TCapacityInterval[] = [
      { kind: "working", start: "", end: "" },
      { kind: "google_busy", start: "", end: "" },
      { kind: "google_training", start: "", end: "", summary: "Network security" },
      { kind: "google_training", start: "", end: "", summary: null },
      { kind: "workshop_hold", start: "", end: "" },
      { kind: "workshop", start: "", end: "", work_item: { name: "Onboarding" } },
      { kind: "workshop", start: "", end: "" },
    ] as unknown as TCapacityInterval[];
    for (const interval of intervals) expect(translatedIntervalLabel(interval, t)).toBe(intervalLabel(interval));
    for (const [kind, label] of Object.entries(CAPACITY_LAYER_LABELS))
      expect(t(CAPACITY_LAYER_LABEL_KEYS[kind as TCapacityInterval["kind"]])).toBe(label);
    expect(DAY_LABEL_KEYS.map((key) => t(key))).toEqual(DAY_LABELS);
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
