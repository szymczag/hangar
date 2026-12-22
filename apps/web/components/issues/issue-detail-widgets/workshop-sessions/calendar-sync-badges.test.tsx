// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CalendarSyncBadges } from "./calendar-sync-badges";

vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
  }),
}));

afterEach(cleanup);

const row = (state: string, code = "") => ({ trainer_id: "t1", state, last_error_code: code, synced_at: null });
const nameFor = () => "Ada";

describe("CalendarSyncBadges", () => {
  it("names the trainer and the translated state", () => {
    render(<CalendarSyncBadges states={[row("synced")] as never} nameFor={nameFor} />);
    expect(
      screen.getByText(
        'workshop_planner.sessions.sync.line {"name":"Ada","status":"workshop_planner.sessions.sync.state.synced"}'
      )
    ).toBeTruthy();
  });

  it("adds the reason a blocked invitation can be acted on", () => {
    render(<CalendarSyncBadges states={[row("blocked", "rule_removed")] as never} nameFor={nameFor} />);
    expect(
      screen.getByText(
        'workshop_planner.sessions.sync.line_with_reason {"name":"Ada","status":"workshop_planner.sessions.sync.state.blocked","reason":"workshop_planner.sessions.sync.reason.rule_removed"}'
      )
    ).toBeTruthy();
  });

  it("reads an unknown state or reason as plainly blocked", () => {
    render(<CalendarSyncBadges states={[row("mystery", "other")] as never} nameFor={nameFor} />);
    expect(
      screen.getByText(
        'workshop_planner.sessions.sync.line {"name":"Ada","status":"workshop_planner.sessions.sync.state.blocked"}'
      )
    ).toBeTruthy();
  });
});
