// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { initPromise } from "@plane/i18n";
import type { TNotification } from "@plane/types";
import { NotificationContent } from "./content";

vi.mock("@/components/editor/lite-text", () => ({ LiteTextEditor: () => null }));

beforeAll(() => initPromise);
afterEach(cleanup);

// The API writes a missing value as "None"
it.each([
  ["estimate_points", "3", "5", "updated estimate points to 5."],
  ["estimate_points", "3", "None", "removed estimate points 3."],
  ["estimate_categories", "S", "None", "removed estimate categories S."],
  ["estimate_time", "None", "90", "updated estimate time to 1h 30m."],
  ["estimate_time", "90", "None", "removed estimate time 1h 30m."],
  ["estimate_point", "None", "None", "removed the estimate point."],
])("tells about %s changing from %s to %s", (field, old_value, new_value, text) => {
  const notification = {
    data: { issue_activity: { field, old_value, new_value, verb: new_value === "None" ? "removed" : "updated" } },
    triggered_by_details: { display_name: "Ada" },
  } as unknown as TNotification;
  const { container } = render(
    <NotificationContent notification={notification} workspaceId="w" workspaceSlug="w" projectId="p" />
  );
  expect(container.textContent?.replace(/\s+/g, " ")).toBe(`Ada ${text}`);
});

it.each([
  ["checklist_tasks_assigned", "assigned you 3 tasks from the workshop checklist"],
  ["checklist_due_dates", "changed the due dates of 3 checklist tasks"],
])("tells about all tasks of a checklist at once: %s", (field, message) => {
  const notification = {
    data: { issue_activity: { field, old_value: "", new_value: "3", verb: "updated" } },
    triggered_by_details: { display_name: "Ada" },
  } as unknown as TNotification;
  const { container } = render(
    <NotificationContent notification={notification} workspaceId="w" workspaceSlug="w" projectId="p" />
  );
  expect(container.textContent?.replace(/\s+/g, " ")).toBe(`Ada ${message}.`);
});
