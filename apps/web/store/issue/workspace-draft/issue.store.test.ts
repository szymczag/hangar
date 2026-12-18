/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * Creating or removing a draft updates the draft count kept with the user's
 * member information, but only while that membership is known: once the
 * permissions store has dropped a workspace whose membership is gone, a draft
 * request finishing late must not create a partial entry that would hide the
 * workspace's no-access screen (FORK.md row 253).
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { IIssueRootStore } from "../root.store";

const createIssue = vi.fn();
const deleteIssue = vi.fn();
vi.mock("@/services/issue/workspace_draft.service", () => ({ default: { createIssue, deleteIssue } }));

const { WorkspaceDraftIssues } = await import("./issue.store");

const draftStore = (workspaceUserInfo: Record<string, { draft_issue_count?: number }>) =>
  new WorkspaceDraftIssues({
    rootStore: { user: { permission: { workspaceUserInfo } } },
  } as unknown as IIssueRootStore);

describe("WorkspaceDraftIssues draft count", () => {
  beforeEach(() => {
    createIssue.mockReset();
    deleteIssue.mockReset();
    createIssue.mockResolvedValue({ id: "draft-1", name: "Draft" });
    deleteIssue.mockResolvedValue(undefined);
  });

  it("counts a created and a deleted draft in a workspace whose membership is known", async () => {
    const workspaceUserInfo: Record<string, { draft_issue_count?: number }> = { acme: { draft_issue_count: 2 } };
    const store = draftStore(workspaceUserInfo);

    await store.createIssue("acme", { name: "Draft" });
    expect(workspaceUserInfo.acme.draft_issue_count).toBe(3);

    await store.deleteIssue("acme", "draft-1");
    expect(workspaceUserInfo.acme.draft_issue_count).toBe(2);
  });

  it("creates no member information for a workspace the permissions store has dropped", async () => {
    const workspaceUserInfo: Record<string, { draft_issue_count?: number }> = { beta: { draft_issue_count: 1 } };
    const store = draftStore(workspaceUserInfo);

    await store.createIssue("acme", { name: "Draft" });
    await store.deleteIssue("acme", "draft-1");

    expect(workspaceUserInfo).toEqual({ beta: { draft_issue_count: 1 } });
  });
});
