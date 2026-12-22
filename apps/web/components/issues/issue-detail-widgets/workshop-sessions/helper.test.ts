/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import type { TWorkshopSchedule } from "@/services/capacity.service";
import {
  blockedSpan,
  describeCalendarRetryError,
  describeScheduleSaveError,
  instantFromLocalValue,
  isSchedulable,
  localValue,
  newSession,
  sessionsSignature,
  toEditableSessions,
  toScheduleInput,
  type TEditableSession,
} from "./helper";

const session = (patch: Partial<TEditableSession> = {}): TEditableSession => ({
  ...newSession(["trainer"]),
  starts_at: "2026-03-10T09:00",
  ends_at: "2026-03-10T13:00",
  ...patch,
});

describe("time conversion", () => {
  it.each([
    ["Europe/Warsaw", "2026-03-10T08:00:00.000Z", "2026-03-10T09:00"],
    ["Europe/Warsaw", "2026-07-10T07:00:00.000Z", "2026-07-10T09:00"],
    ["America/New_York", "2026-03-10T13:00:00.000Z", "2026-03-10T09:00"],
    ["UTC", "2026-03-10T09:00:00.000Z", "2026-03-10T09:00"],
  ])("shows an instant as wall-clock time in %s", (timeZone, instant, wallClock) => {
    expect(localValue(instant, timeZone)).toBe(wallClock);
    expect(instantFromLocalValue(wallClock, timeZone)?.toISOString()).toBe(instant);
  });

  it("does not depend on the browser's zone", () => {
    // Same instant, two viewers: each sees their own wall clock.
    const instant = "2026-10-25T00:30:00.000Z";
    expect(localValue(instant, "Europe/Warsaw")).toBe("2026-10-25T02:30");
    expect(localValue(instant, "Asia/Tokyo")).toBe("2026-10-25T09:30");
  });

  it("treats empty and malformed values as no time", () => {
    expect(localValue(null, "UTC")).toBe("");
    expect(localValue("", "UTC")).toBe("");
    expect(localValue("not a date", "UTC")).toBe("");
    expect(instantFromLocalValue("", "UTC")).toBeNull();
    expect(instantFromLocalValue("2026-03-10", "UTC")).toBeNull();
  });

  it("presents the schedule's sessions in the viewer's zone", () => {
    const schedule = {
      issue_id: "issue",
      starts_at: "2026-03-10T08:00:00Z",
      ends_at: "2026-03-10T12:00:00Z",
      preparation_minutes: 0,
      travel_before_minutes: 0,
      travel_after_minutes: 0,
      sessions: [
        {
          id: "s1",
          starts_at: "2026-03-10T08:00:00Z",
          ends_at: "2026-03-10T12:00:00Z",
          preparation_minutes: 15,
          travel_before_minutes: 0,
          travel_after_minutes: 0,
          trainer_ids: ["trainer"],
        },
      ],
    } satisfies TWorkshopSchedule;
    const [editable] = toEditableSessions(schedule, ["trainer"], "Europe/Warsaw");
    expect(editable).toMatchObject({
      id: "s1",
      localId: "s1",
      starts_at: "2026-03-10T09:00",
      ends_at: "2026-03-10T13:00",
    });
  });

  it("presents a schedule from before multi-session support as one session", () => {
    const schedule = {
      issue_id: "issue",
      starts_at: "2026-03-10T08:00:00Z",
      ends_at: "2026-03-10T12:00:00Z",
      preparation_minutes: 30,
      travel_before_minutes: 0,
      travel_after_minutes: 0,
      sessions: [],
    } satisfies TWorkshopSchedule;
    const sessions = toEditableSessions(schedule, ["a", "b"], "UTC");
    expect(sessions).toHaveLength(1);
    expect(sessions[0]).toMatchObject({ id: null, starts_at: "2026-03-10T08:00", trainer_ids: ["a", "b"] });
    expect(toEditableSessions(null, ["a"], "UTC")).toEqual([]);
  });

  it("sends instants, not wall-clock values, and leaves out the editor's own fields", () => {
    const input = toScheduleInput(
      [session({ calendar_sync: [{ trainer_id: "t", state: "synced", last_error_code: "", synced_at: null }] })],
      "Europe/Warsaw"
    );
    expect(input.sessions[0]).toEqual({
      starts_at: "2026-03-10T08:00:00.000Z",
      ends_at: "2026-03-10T12:00:00.000Z",
      preparation_minutes: 0,
      travel_before_minutes: 0,
      travel_after_minutes: 0,
      trainer_ids: ["trainer"],
    });
  });
});

describe("isSchedulable", () => {
  it("needs at least one session", () => {
    expect(isSchedulable([])).toBe(false);
  });

  it("needs a start, an end and a trainer on every session", () => {
    expect(isSchedulable([session()])).toBe(true);
    expect(isSchedulable([session(), session({ starts_at: "" })])).toBe(false);
    expect(isSchedulable([session({ ends_at: "" })])).toBe(false);
    expect(isSchedulable([session({ trainer_ids: [] })])).toBe(false);
  });
});

describe("blockedSpan", () => {
  it("adds preparation and travel to the session, in the viewer's zone", () => {
    const span = blockedSpan(
      session({ preparation_minutes: 30, travel_before_minutes: 45, travel_after_minutes: 60 }),
      "Europe/Warsaw"
    );
    expect(span?.from.toISOString()).toBe("2026-03-10T06:45:00.000Z");
    expect(span?.until.toISOString()).toBe("2026-03-10T13:00:00.000Z");
  });

  it("is unknown until both ends are set", () => {
    expect(blockedSpan(session({ ends_at: "" }), "UTC")).toBeNull();
    expect(blockedSpan(session({ starts_at: "" }), "UTC")).toBeNull();
  });
});

describe("sessionsSignature", () => {
  it("ignores row keys, calendar state and trainer order", () => {
    const left = session({ trainer_ids: ["a", "b"] });
    const right = {
      ...left,
      localId: "another",
      trainer_ids: ["b", "a"],
      calendar_sync: [{ trainer_id: "a", state: "pending" as const, last_error_code: "", synced_at: null }],
    };
    expect(sessionsSignature([left])).toBe(sessionsSignature([right]));
  });

  it("changes with anything that would be saved", () => {
    const base = session();
    expect(sessionsSignature([base])).not.toBe(sessionsSignature([{ ...base, ends_at: "2026-03-10T14:00" }]));
    expect(sessionsSignature([base])).not.toBe(sessionsSignature([{ ...base, preparation_minutes: 15 }]));
    expect(sessionsSignature([base])).not.toBe(sessionsSignature([base, base]));
  });
});

const saveErrorKey = (suffix: string) => `workshop_planner.sessions.save_failed.${suffix}`;

describe("describeScheduleSaveError", () => {
  const key = saveErrorKey;

  it.each([
    [
      "Sessions 1 and 3 put the same trainer in two places at once.",
      { key: key("same_trainer_twice"), params: { first: 1, second: 3 } },
    ],
    [
      "Session 2 collides with something already booked for Ada Lovelace.",
      { key: key("double_booked"), params: { session: 2, trainer: "Ada Lovelace" } },
    ],
    ["Only Workshop work items may be scheduled.", { key: key("not_workshop"), params: {} }],
    ["A Workshop requires at least one trainer.", { key: key("no_trainer"), params: {} }],
    ["Every Workshop assignee must be an active trainer.", { key: key("inactive_assignee"), params: {} }],
    ["A Workshop requires between 1 and 50 sessions.", { key: key("session_count"), params: {} }],
    ["Session 4 requires a valid timezone-aware range.", { key: key("invalid_range"), params: { session: 4 } }],
    ["Session 1 may not exceed seven days.", { key: key("too_long"), params: { session: 1 } }],
    ["Session 2: travel_after_minutes must be an integer.", { key: key("invalid_buffer"), params: { session: 2 } }],
    [
      "Session 2: preparation_minutes must be between 0 and 1440.",
      { key: key("invalid_buffer"), params: { session: 2 } },
    ],
    ["Session 3 requires at least one trainer.", { key: key("session_no_trainer"), params: { session: 3 } }],
    [
      "Every trainer in session 5 must be an active Workshop assignee.",
      { key: key("trainer_not_assignee"), params: { session: 5 } },
    ],
    ["Session 1 contains an invalid trainer ID.", { key: key("trainer_not_assignee"), params: { session: 1 } }],
    ["Session IDs must be unique and belong to this Workshop.", { key: key("stale"), params: {} }],
    ["A session ID must be a UUID.", { key: key("stale"), params: {} }],
  ])("maps %s", (error, expected) => {
    expect(describeScheduleSaveError({ error })).toEqual(expected);
  });

  it.each([
    ["same_trainer_twice", { first: 1, second: 3 }, "same_trainer_twice"],
    ["double_booked", { session: 2, trainer: "Ada Lovelace" }, "double_booked"],
    ["no_trainer", {}, "no_trainer"],
    ["session_count", { max: 50 }, "session_count"],
    ["invalid_buffer", { session: 2, field: "travel_after_minutes" }, "invalid_buffer"],
    ["invalid_trainer_id", { session: 1 }, "trainer_not_assignee"],
    ["invalid_session_id", { session: 1 }, "stale"],
    ["unknown_session", {}, "stale"],
  ])("maps the code %s without reading the text", (code, params, suffix) => {
    expect(describeScheduleSaveError({ error: "Worded differently.", code, params })).toEqual({
      key: key(suffix),
      params,
    });
  });

  it("falls back to the text for a code it does not know", () => {
    expect(
      describeScheduleSaveError({ error: "Session 1 may not exceed seven days.", code: "something_new", params: {} })
    ).toEqual({ key: key("too_long"), params: { session: 1 } });
    expect(describeScheduleSaveError({ error: "Session 1 must be an object.", code: "invalid_session" })).toEqual({
      text: "Session 1 must be an object.",
    });
  });

  it("keeps only plain values from the code's params", () => {
    expect(describeScheduleSaveError({ code: "too_long", params: { session: 3, extra: { nested: true } } })).toEqual({
      key: key("too_long"),
      params: { session: 3 },
    });
  });

  it("shows a refusal it does not know in the server's words", () => {
    expect(describeScheduleSaveError({ error: "Something new." })).toEqual({ text: "Something new." });
    expect(describeScheduleSaveError({ detail: "Not found." })).toEqual({ text: "Not found." });
  });

  it("falls back to generic advice without a message", () => {
    expect(describeScheduleSaveError(new TypeError("Network"))).toEqual({ key: key("generic") });
    expect(describeScheduleSaveError(undefined)).toEqual({ key: key("generic") });
  });
});

describe("describeCalendarRetryError", () => {
  it("explains that write-back is off", () => {
    expect(describeCalendarRetryError({ error: "Calendar write-back is disabled." })).toEqual({
      key: "workshop_planner.sessions.retry_failed.writeback_disabled",
    });
  });

  it("shows other refusals and falls back to generic advice", () => {
    expect(describeCalendarRetryError({ detail: "Not found." })).toEqual({ text: "Not found." });
    expect(describeCalendarRetryError(null)).toEqual({ key: "workshop_planner.sessions.retry_failed.generic" });
  });
});
