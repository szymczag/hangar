// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { initPromise } from "@plane/i18n";
import { IssueActivityItem } from "./activity-list";

const state = vi.hoisted(() => ({ activity: {} as Record<string, unknown> }));

vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({ activity: { getActivityById: () => state.activity }, comment: {} }),
}));
vi.mock("@/components/relations", () => ({ useTimeLineRelationOptions: () => ({}) }));
vi.mock("./actions/helpers/activity-block", () => ({
  IssueActivityBlockComponent: ({ children }: { children: ReactNode }) => <p>{children}</p>,
}));

beforeAll(() => initPromise);
afterEach(cleanup);

it.each([
  ["estimate_points", "3", "5", "set the estimate point to 5."],
  ["estimate_points", "3", null, "removed the estimate point 3."],
  ["estimate_categories", "S", null, "removed the estimate point S."],
  ["estimate_time", null, "90", "set the estimate point to 1h 30m."],
  ["estimate_time", "90", null, "removed the estimate point 1h 30m."],
  // The value is gone, so its type is unknown
  ["estimate_point", null, null, "removed the estimate point."],
])("shows %s changing from %s to %s", (field, old_value, new_value, text) => {
  state.activity = { field, old_value, new_value, verb: new_value ? "updated" : "removed" };
  const { container } = render(<IssueActivityItem activityId="a" ends={undefined} />);
  expect(container.textContent).toBe(text);
});
