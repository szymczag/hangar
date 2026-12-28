/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { EIssuesStoreType } from "@plane/types";

const saved = vi.hoisted(() => ({ filters: "" }));

vi.mock("@/lib/local-storage", () => ({ storage: { get: () => saved.filters, set: vi.fn() } }));
vi.mock("@/services/issue_filter.service", () => ({ IssueFiltersService: class {} }));
vi.mock("@/services/workspace.service", () => ({ WorkspaceService: class {} }));

import { ProfileIssuesFilter } from "./profile/filter.store";
import type { IIssueRootStore } from "./root.store";
import { WorkspaceIssuesFilter } from "./workspace/filter.store";

const root = { userId: "ada", currentUserId: "ada" } as IIssueRootStore;
const save = (entry: object) => {
  saved.filters = JSON.stringify([{ workspaceSlug: "acme", ...entry }]);
};

beforeEach(() => {
  saved.filters = "";
});

describe("sub-work items in Your work", () => {
  const load = async () => {
    const store = new ProfileIssuesFilter(root);
    await store.fetchFilters("acme", "ada");
    return store.getAppliedFilters("ada")?.sub_issue;
  };

  it("are shown until the person chooses otherwise", async () => {
    expect(await load()).toBe(true);
  });

  it("stay hidden for a person who has saved that", async () => {
    save({
      key: EIssuesStoreType.PROFILE,
      viewId: "ada",
      filters: { display_filters: { layout: "list", sub_issue: false } },
    });
    expect(await load()).toBe(false);
  });

  it("are shown when only the visible properties were saved", async () => {
    save({ key: EIssuesStoreType.PROFILE, viewId: "ada", filters: { display_properties: { labels: false } } });
    expect(await load()).toBe(true);
  });
});

describe("sub-work items in the workspace views", () => {
  const load = async (viewId: string) => {
    const store = new WorkspaceIssuesFilter(root);
    await store.fetchFilters("acme", viewId);
    return store.getAppliedFilters(viewId)?.sub_issue;
  };

  it.each([
    ["assigned", true],
    ["created", true],
    ["subscribed", true],
    ["all-issues", false],
  ])("%s starts with them: %s", async (viewId, shown) => {
    expect(await load(viewId)).toBe(shown);
  });

  it("stay hidden for a person who has saved that", async () => {
    save({
      key: EIssuesStoreType.GLOBAL,
      userId: "assigned",
      filters: { display_filters: { layout: "spreadsheet", sub_issue: false } },
    });
    expect(await load("assigned")).toBe(false);
  });
});
