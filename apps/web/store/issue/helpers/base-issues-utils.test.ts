/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { ISSUE_DISPLAY_FILTERS_BY_PAGE } from "@plane/constants";
import type { TIssue } from "@plane/types";
import { getOrderedWorkItems } from "./base-issues-utils";

const item = (id: string, target_date: string | null) => ({ id, target_date }) as TIssue;

describe("sub-work items by due date", () => {
  it("goes either way, keeps ties in place and leaves empty dates last", () => {
    const items = [
      item("none", null),
      item("late", "2027-02-01"),
      item("tie-a", "2027-01-05"),
      item("tie-b", "2027-01-05"),
      item("early", "2026-12-30"),
    ];
    expect(getOrderedWorkItems(items, "target_date")).toEqual(["early", "tie-a", "tie-b", "late", "none"]);
    expect(getOrderedWorkItems(items, "-target_date")).toEqual(["late", "tie-a", "tie-b", "early", "none"]);
  });

  it("is offered in the order menu of sub-work items", () => {
    const { order_by } = ISSUE_DISPLAY_FILTERS_BY_PAGE.sub_work_items.layoutOptions.list.display_filters;
    expect(order_by).toContain("target_date");
  });
});
