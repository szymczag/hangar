/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TZDate } from "@date-fns/tz";
import { v4 as uuidv4 } from "uuid";
import type {
  TChecklistDates,
  TWorkshopSchedule,
  TWorkshopScheduleInput,
  TWorkshopSession,
} from "@/services/capacity.service";

/** A session being edited, before it has an id from the server. */
export type TEditableSession = Omit<TWorkshopSession, "id"> & { id?: string | null; localId: string };

/** The id the sessions section is anchored on, so the summary can scroll to it. */
export const WORKSHOP_SESSIONS_ANCHOR = "workshop-sessions";

const pad = (value: number) => String(value).padStart(2, "0");

/**
 * An ISO instant as the value a `datetime-local` input expects, in `timeZone`.
 *
 * That input has no zone of its own: it holds wall-clock time. The widget reads
 * and writes that wall clock in the viewer's zone -- the same one the planner
 * uses -- rather than whatever zone the browser happens to be in.
 */
export const localValue = (value: string | null | undefined, timeZone: string): string => {
  if (!value) return "";
  const date = new TZDate(new Date(value).getTime(), timeZone);
  if (Number.isNaN(date.getTime())) return "";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(
    date.getMinutes()
  )}`;
};

/** The instant a `datetime-local` value names in `timeZone`, or null when it names none. */
export const instantFromLocalValue = (value: string, timeZone: string): Date | null => {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
  if (!match) return null;
  const [, year, month, day, hours, minutes] = match.map(Number);
  return new Date(new TZDate(year, month - 1, day, hours, minutes, timeZone).getTime());
};

export const newSession = (trainerIds: string[]): TEditableSession => ({
  localId: uuidv4(),
  starts_at: "",
  ends_at: "",
  preparation_minutes: 0,
  travel_before_minutes: 0,
  travel_after_minutes: 0,
  trainer_ids: trainerIds,
});

/**
 * The schedule as a list of editable sessions.
 *
 * A schedule saved before multi-session support has its times on the schedule
 * itself rather than in `sessions`, so it is presented as a single session --
 * the same shape the editor writes back, which is what lets an old schedule be
 * edited without a migration step.
 */
export function toEditableSessions(
  schedule: TWorkshopSchedule | null | undefined,
  assigneeIds: string[],
  timeZone: string
): TEditableSession[] {
  const source: TWorkshopSession[] = schedule?.sessions?.length
    ? schedule.sessions
    : schedule
      ? [
          {
            id: null,
            starts_at: schedule.starts_at,
            ends_at: schedule.ends_at,
            preparation_minutes: schedule.preparation_minutes,
            travel_before_minutes: schedule.travel_before_minutes,
            travel_after_minutes: schedule.travel_after_minutes,
            trainer_ids: assigneeIds,
          },
        ]
      : [];

  return source.map((session) => ({
    id: session.id,
    localId: session.id ?? uuidv4(),
    starts_at: localValue(session.starts_at, timeZone),
    ends_at: localValue(session.ends_at, timeZone),
    preparation_minutes: session.preparation_minutes,
    travel_before_minutes: session.travel_before_minutes,
    travel_after_minutes: session.travel_after_minutes,
    trainer_ids: session.trainer_ids,
    calendar_sync: session.calendar_sync,
  }));
}

/** The span a session actually costs a trainer, buffers included. */
export function blockedSpan(session: TEditableSession, timeZone: string): { from: Date; until: Date } | null {
  const starts = instantFromLocalValue(session.starts_at, timeZone);
  const ends = instantFromLocalValue(session.ends_at, timeZone);
  if (!starts || !ends) return null;
  const from = new Date(starts.getTime() - (session.preparation_minutes + session.travel_before_minutes) * 60_000);
  const until = new Date(ends.getTime() + session.travel_after_minutes * 60_000);
  return { from, until };
}

/** Whether every session carries the fields the endpoint requires. */
export const isSchedulable = (sessions: TEditableSession[]): boolean =>
  sessions.length > 0 &&
  sessions.every((session) => session.starts_at && session.ends_at && session.trainer_ids.length > 0);

/**
 * What the editor holds, without the parts that do not make it a different
 * schedule: the row keys the editor invents and the calendar state the server
 * reports. Two buffers with the same signature would save the same thing.
 */
export const sessionsSignature = (sessions: TEditableSession[]): string =>
  JSON.stringify(
    sessions.map((session) => [
      session.id ?? null,
      session.starts_at,
      session.ends_at,
      session.preparation_minutes,
      session.travel_before_minutes,
      session.travel_after_minutes,
      // oxlint-disable-next-line unicorn/no-array-sort -- sorts a copy
      [...session.trainer_ids].sort(),
    ])
  );

/** The sessions as the endpoint takes them: instants, not wall-clock values. */
export const toScheduleInput = (sessions: TEditableSession[], timeZone: string): TWorkshopScheduleInput => ({
  sessions: sessions.map(({ localId: _localId, calendar_sync: _calendarSync, ...session }) => ({
    ...session,
    starts_at: instantFromLocalValue(session.starts_at, timeZone)?.toISOString() ?? session.starts_at,
    ends_at: instantFromLocalValue(session.ends_at, timeZone)?.toISOString() ?? session.ends_at,
  })),
});

/** What saving a schedule did to the checklist's due dates, in one or two sentences; empty when it changed none. */
export const describeChecklistDates = (
  dates: TChecklistDates | undefined,
  t: (key: string, params?: Record<string, unknown>) => string
): string => {
  if (!dates?.changed) return "";
  const changed = t("workshop_planner.checklist_dates.changed", { count: dates.changed });
  if (!dates.due_today) return changed;
  return `${changed} ${t("workshop_planner.checklist_dates.due_today", { count: dates.due_today })}`;
};

/** A refusal as an i18n key and its values, or the server's own words when no key fits. */
export type TScheduleError = { key: string; params?: Record<string, string | number> } | { text: string };

const SAVE_ERRORS: Array<[RegExp, string, (match: RegExpExecArray) => Record<string, string | number>]> = [
  [
    /^Sessions (\d+) and (\d+) put the same trainer in two places at once\.$/,
    "same_trainer_twice",
    (match) => ({ first: Number(match[1]), second: Number(match[2]) }),
  ],
  [
    /^Session (\d+) collides with something already booked for (.+)\.$/,
    "double_booked",
    (match) => ({ session: Number(match[1]), trainer: match[2] }),
  ],
  [/^Only Workshop work items may be scheduled\.$/, "not_workshop", () => ({})],
  [/^A Workshop requires at least one trainer\.$/, "no_trainer", () => ({})],
  [/^Every Workshop assignee must be an active trainer\.$/, "inactive_assignee", () => ({})],
  [/^A Workshop requires between 1 and 50 sessions\.$/, "session_count", () => ({})],
  [
    /^Session (\d+) requires a valid timezone-aware range\.$/,
    "invalid_range",
    (match) => ({ session: Number(match[1]) }),
  ],
  [/^Session (\d+) may not exceed seven days\.$/, "too_long", (match) => ({ session: Number(match[1]) })],
  [
    /^Session (\d+): \w+ must be (?:an integer|between 0 and 1440)\.$/,
    "invalid_buffer",
    (match) => ({
      session: Number(match[1]),
    }),
  ],
  [/^Session (\d+) requires at least one trainer\.$/, "session_no_trainer", (match) => ({ session: Number(match[1]) })],
  [
    /^Every trainer in session (\d+) must be an active Workshop assignee\.$/,
    "trainer_not_assignee",
    (match) => ({ session: Number(match[1]) }),
  ],
  [
    /^Session (\d+) contains an invalid trainer ID\.$/,
    "trainer_not_assignee",
    (match) => ({ session: Number(match[1]) }),
  ],
  [/^(?:Session IDs must be unique and belong to this Workshop|A session ID must be a UUID)\.$/, "stale", () => ({})],
];

/** Server codes whose copy is shared with another code; every other known code is its own key. */
const CODE_KEYS: Record<string, string> = {
  invalid_trainer_id: "trainer_not_assignee",
  invalid_session_id: "stale",
  unknown_session: "stale",
};
const KNOWN_KEYS = new Set(SAVE_ERRORS.map(([, key]) => key));

/** The refusal's machine `code` and the values it names, when the server sent one this list knows. */
const serverCode = (error: unknown): TScheduleError | null => {
  if (!error || typeof error !== "object") return null;
  const payload = error as { code?: unknown; params?: unknown };
  if (typeof payload.code !== "string") return null;
  const key = CODE_KEYS[payload.code] ?? payload.code;
  if (!KNOWN_KEYS.has(key)) return null;
  const params: Record<string, string | number> = {};
  if (payload.params && typeof payload.params === "object") {
    for (const [name, value] of Object.entries(payload.params)) {
      if (typeof value === "string" || typeof value === "number") params[name] = value;
    }
  }
  return { key: `workshop_planner.sessions.save_failed.${key}`, params };
};

const serverText = (error: unknown): string | null => {
  if (!error || typeof error !== "object") return null;
  const payload = error as { error?: unknown; detail?: unknown };
  if (typeof payload.error === "string" && payload.error) return payload.error;
  if (typeof payload.detail === "string" && payload.detail) return payload.detail;
  return null;
};

/**
 * Why saving a schedule was refused, in words the person can act on.
 *
 * The endpoint answers a double booking with 409 and every other refusal with a
 * 400 naming the session at fault. Those are mapped to translated copy by their
 * `code`, or by their text from a server that sends none; a message this list
 * does not know is shown as the server wrote it, and no message at all falls
 * back to the generic advice.
 */
export function describeScheduleSaveError(error: unknown): TScheduleError {
  const coded = serverCode(error);
  if (coded) return coded;
  const text = serverText(error);
  if (!text) return { key: "workshop_planner.sessions.save_failed.generic" };
  for (const [pattern, key, params] of SAVE_ERRORS) {
    const match = pattern.exec(text);
    if (match) return { key: `workshop_planner.sessions.save_failed.${key}`, params: params(match) };
  }
  return { text };
}

/** Why asking the calendar to try again was refused. */
export function describeCalendarRetryError(error: unknown): TScheduleError {
  const text = serverText(error);
  if (text === "Calendar write-back is disabled.")
    return { key: "workshop_planner.sessions.retry_failed.writeback_disabled" };
  return text ? { text } : { key: "workshop_planner.sessions.retry_failed.generic" };
}
