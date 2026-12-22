/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TZDate } from "@date-fns/tz";
import type { TCapacityInterval } from "@/services/capacity.service";
import type { TTranslate } from "./capacity-format.utils";

export type TTimelineRange = { start: string; end: string };

export function dayBounds(weekStart: Date, dayIndex: number) {
  const start = new TZDate(
    weekStart.getFullYear(),
    weekStart.getMonth(),
    weekStart.getDate() + dayIndex,
    0,
    0,
    0,
    0,
    weekStart instanceof TZDate ? weekStart.timeZone : undefined
  );
  const end = new TZDate(
    weekStart.getFullYear(),
    weekStart.getMonth(),
    weekStart.getDate() + dayIndex + 1,
    0,
    0,
    0,
    0,
    weekStart instanceof TZDate ? weekStart.timeZone : undefined
  );
  return { start, end };
}

export function intervalPosition(interval: { start: string; end: string }, dayStart: Date, dayEnd: Date) {
  const start = Math.max(new Date(interval.start).getTime(), dayStart.getTime());
  const end = Math.min(new Date(interval.end).getTime(), dayEnd.getTime());
  if (start >= end) return null;
  const duration = dayEnd.getTime() - dayStart.getTime();
  return {
    left: `${((start - dayStart.getTime()) / duration) * 100}%`,
    width: `${((end - start) / duration) * 100}%`,
  };
}

/**
 * `intervalLabel`, translated. Kept beside the English one, which existing
 * callers still use.
 */
export function translatedIntervalLabel(interval: TCapacityInterval, t: TTranslate) {
  if (interval.kind === "working") return t("workshop_planner.format.interval.working");
  if (interval.kind === "google_training")
    return interval.summary
      ? t("workshop_planner.format.interval.training", { summary: interval.summary })
      : t("workshop_planner.format.interval.training_invitation");
  if (interval.kind === "google_busy") return t("workshop_planner.format.interval.google_busy");
  if (interval.kind === "workshop_hold") return t("workshop_planner.format.interval.workshop_hold");
  return interval.work_item?.name
    ? t("workshop_planner.format.interval.workshop", { name: interval.work_item.name })
    : t("workshop_planner.format.interval.workshop_restricted");
}

export function intervalLabel(interval: TCapacityInterval) {
  if (interval.kind === "working") return "Working hours";
  // The title comes from what the sweep recorded, and only for a viewer
  // entitled to it. Everybody else gets the generic label, exactly as a
  // restricted work item does below.
  if (interval.kind === "google_training")
    return interval.summary ? `Training: ${interval.summary}` : "Training invitation";
  if (interval.kind === "google_busy") return "Busy — Google Calendar";
  if (interval.kind === "workshop_hold") return "Workshop planning hold";
  return interval.work_item?.name ? `Workshop: ${interval.work_item.name}` : "Workshop (details restricted)";
}

function mergeRanges(ranges: TTimelineRange[]) {
  const normalized = ranges
    .map((range) => ({ start: new Date(range.start).getTime(), end: new Date(range.end).getTime() }))
    .filter((range) => range.start < range.end);
  const sorted: Array<{ start: number; end: number }> = [];
  for (const range of normalized) {
    const insertionIndex = sorted.findIndex((candidate) => candidate.start > range.start);
    if (insertionIndex === -1) sorted.push(range);
    else sorted.splice(insertionIndex, 0, range);
  }
  const merged: Array<{ start: number; end: number }> = [];
  for (const range of sorted) {
    const previous = merged.at(-1);
    if (previous && range.start <= previous.end) previous.end = Math.max(previous.end, range.end);
    else merged.push({ ...range });
  }
  return merged;
}

export function availableRanges(intervals: TCapacityInterval[], dayStart: Date, dayEnd: Date): TTimelineRange[] {
  const clip = (interval: TTimelineRange) => ({
    start: Math.max(new Date(interval.start).getTime(), dayStart.getTime()),
    end: Math.min(new Date(interval.end).getTime(), dayEnd.getTime()),
  });
  const working = mergeRanges(
    intervals
      .filter((interval) => interval.kind === "working")
      .map(clip)
      .filter((interval) => interval.start < interval.end)
      .map((interval) => ({ start: new Date(interval.start).toISOString(), end: new Date(interval.end).toISOString() }))
  );
  const blockers = mergeRanges(
    intervals
      .filter((interval) => interval.kind !== "working")
      .map(clip)
      .filter((interval) => interval.start < interval.end)
      .map((interval) => ({ start: new Date(interval.start).toISOString(), end: new Date(interval.end).toISOString() }))
  );
  const result: Array<{ start: number; end: number }> = [];
  for (const window of working) {
    let cursor = window.start;
    for (const blocker of blockers) {
      if (blocker.end <= cursor || blocker.start >= window.end) continue;
      if (cursor < blocker.start) result.push({ start: cursor, end: Math.min(blocker.start, window.end) });
      cursor = Math.max(cursor, blocker.end);
      if (cursor >= window.end) break;
    }
    if (cursor < window.end) result.push({ start: cursor, end: window.end });
  }
  return result.map((range) => ({
    start: new Date(range.start).toISOString(),
    end: new Date(range.end).toISOString(),
  }));
}

export function clippedRanges(intervals: TTimelineRange[], dayStart: Date, dayEnd: Date): TTimelineRange[] {
  return intervals.flatMap((interval) => {
    const start = Math.max(new Date(interval.start).getTime(), dayStart.getTime());
    const end = Math.min(new Date(interval.end).getTime(), dayEnd.getTime());
    return start < end ? [{ start: new Date(start).toISOString(), end: new Date(end).toISOString() }] : [];
  });
}

export function rangeMinutes(ranges: TTimelineRange[]) {
  return Math.round(
    ranges.reduce((total, range) => total + new Date(range.end).getTime() - new Date(range.start).getTime(), 0) / 60_000
  );
}

function formatTime(value: string, timeZone?: string) {
  return new Date(value).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", timeZone });
}

export function formatRange(range: TTimelineRange, timeZone?: string) {
  return `${formatTime(range.start, timeZone)}–${formatTime(range.end, timeZone)}`;
}

export const CAPACITY_INTERVAL_LAYERS: TCapacityInterval["kind"][] = [
  "working",
  "google_busy",
  "google_training",
  "workshop_hold",
  "workshop",
];

export const CAPACITY_LAYER_LABELS: Record<TCapacityInterval["kind"], string> = {
  working: "Working hours",
  google_busy: "Google busy",
  google_training: "Training",
  workshop_hold: "Reservations",
  workshop: "Workshops",
};

/** Translation keys for CAPACITY_LAYER_LABELS. */
export const CAPACITY_LAYER_LABEL_KEYS: Record<TCapacityInterval["kind"], string> = {
  working: "workshop_planner.format.layers.working",
  google_busy: "workshop_planner.format.layers.google_busy",
  google_training: "workshop_planner.format.layers.google_training",
  workshop_hold: "workshop_planner.format.layers.workshop_hold",
  workshop: "workshop_planner.format.layers.workshop",
};

/** Layers shown when nothing narrows them: all of them. */
export const ALL_CAPACITY_LAYERS = new Set(CAPACITY_INTERVAL_LAYERS);

/**
 * The layers named by `?layers=`, or all of them.
 *
 * An empty or unrecognized parameter means "no filter" rather than "nothing":
 * a URL somebody trimmed by hand should show the ledger, not a blank week.
 * Working hours are always kept, because they are the canvas the rest is drawn
 * on -- hiding them leaves bars floating over nothing.
 */
export function parseLayerParam(value: string | null | undefined): Set<TCapacityInterval["kind"]> {
  const named = (value ?? "")
    .split(",")
    .map((entry) => entry.trim())
    .filter((entry): entry is TCapacityInterval["kind"] => (CAPACITY_INTERVAL_LAYERS as string[]).includes(entry));
  if (named.length === 0) return new Set(ALL_CAPACITY_LAYERS);
  return new Set<TCapacityInterval["kind"]>(["working", ...named]);
}

export function formatLayerParam(layers: Set<TCapacityInterval["kind"]>) {
  const named = CAPACITY_INTERVAL_LAYERS.filter((kind) => layers.has(kind));
  return named.length === CAPACITY_INTERVAL_LAYERS.length ? "" : named.join(",");
}

/** The shortcut the coordinator actually asked for. */
export const ONLY_TRAINING_LAYERS = new Set<TCapacityInterval["kind"]>(["working", "google_training"]);

export function isOnlyTraining(layers: Set<TCapacityInterval["kind"]>) {
  return layers.size === ONLY_TRAINING_LAYERS.size && [...ONLY_TRAINING_LAYERS].every((kind) => layers.has(kind));
}
