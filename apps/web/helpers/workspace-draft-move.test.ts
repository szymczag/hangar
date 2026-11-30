/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it, vi } from "vitest";
import type { TIssue, TWorkspaceDraftIssue } from "@plane/types";
import {
  buildDraftToIssuePayload,
  hasEnteredPropertyValues,
  moveWorkspaceDraftToProject,
} from "./workspace-draft-move";

const DRAFT_ID = "draft-1";
const PROJECT_ID = "project-1";

const draft = (overrides: Record<string, unknown> = {}) =>
  ({
    id: DRAFT_ID,
    name: "Draft",
    project_id: PROJECT_ID,
    description_html: '<p><image-component src="asset-1"></image-component></p>',
    type_id: null,
    ...overrides,
  }) as unknown as Partial<TWorkspaceDraftIssue>;

const createdIssue = (overrides: Partial<TIssue> = {}) =>
  ({ id: "issue-1", project_id: PROJECT_ID, type_id: "default-type", ...overrides }) as TIssue;

describe("buildDraftToIssuePayload", () => {
  it("leaves out an empty type, which the work item endpoint refuses as null", () => {
    expect(buildDraftToIssuePayload(draft(), { type_id: null })).not.toHaveProperty("type_id");
    expect(buildDraftToIssuePayload(draft(), {})).not.toHaveProperty("type_id");
    expect(buildDraftToIssuePayload(draft({ type_id: "" }), {})).not.toHaveProperty("type_id");
  });

  it("keeps a chosen type, the dialog's over the draft's", () => {
    expect(buildDraftToIssuePayload(draft({ type_id: "draft-type" }), {}).type_id).toBe("draft-type");
    expect(buildDraftToIssuePayload(draft({ type_id: "draft-type" }), { type_id: "dialog-type" }).type_id).toBe(
      "dialog-type"
    );
  });

  it("sends the dialog's description, so its pending images are bound on conversion", () => {
    const html = '<p><image-component src="asset-2"></image-component></p>';
    expect(buildDraftToIssuePayload(draft(), { description_html: html })).toHaveProperty("description_html", html);
  });
});

describe("moveWorkspaceDraftToProject", () => {
  it("converts first, then saves property values against the new work item, not the draft", async () => {
    const calls: string[] = [];
    const moveIssue = vi.fn(async () => {
      calls.push("move");
      return createdIssue({ type_id: "typed" });
    });
    const savePropertyValues = vi.fn(async () => {
      calls.push("save");
    });

    const result = await moveWorkspaceDraftToProject({
      draft: draft({ type_id: "typed" }),
      formValues: { name: "Renamed" },
      moveIssue,
      savePropertyValues,
    });

    expect(calls).toEqual(["move", "save"]);
    expect(result).toEqual({ status: "moved", issue: createdIssue({ type_id: "typed" }) });
    expect(moveIssue).toHaveBeenCalledWith(expect.objectContaining({ name: "Renamed", type_id: "typed" }));
    expect(savePropertyValues).toHaveBeenCalledWith({
      issueId: "issue-1",
      projectId: PROJECT_ID,
      issueTypeId: "typed",
    });
    expect(savePropertyValues).not.toHaveBeenCalledWith(expect.objectContaining({ issueId: DRAFT_ID }));
  });

  it("uses the type the API assigned when the draft had none", async () => {
    const savePropertyValues = vi.fn(async () => {});
    await moveWorkspaceDraftToProject({
      draft: draft(),
      formValues: { type_id: null },
      moveIssue: async () => createdIssue(),
      savePropertyValues,
    });
    expect(savePropertyValues).toHaveBeenCalledWith(expect.objectContaining({ issueTypeId: "default-type" }));
  });

  it("rejects when the conversion fails, and writes no property values", async () => {
    const savePropertyValues = vi.fn(async () => {});
    await expect(
      moveWorkspaceDraftToProject({
        draft: draft(),
        formValues: {},
        moveIssue: async () => Promise.reject({ status: 400 }),
        savePropertyValues,
      })
    ).rejects.toEqual({ status: 400 });
    expect(savePropertyValues).not.toHaveBeenCalled();
  });

  it("reports a failed property write as a completed move, since the draft is gone", async () => {
    const failure = { error: "Required properties missing" };
    const result = await moveWorkspaceDraftToProject({
      draft: draft(),
      formValues: {},
      moveIssue: async () => createdIssue(),
      savePropertyValues: async () => Promise.reject(failure),
    });
    expect(result).toEqual({ status: "moved_without_properties", issue: createdIssue(), error: failure });
  });
});

describe("hasEnteredPropertyValues", () => {
  it("is false when nothing was typed", () => {
    expect(hasEnteredPropertyValues(undefined)).toBe(false);
    expect(hasEnteredPropertyValues({})).toBe(false);
    expect(hasEnteredPropertyValues({ a: [], b: [""], c: [null] })).toBe(false);
  });

  it("is true when any property holds a value", () => {
    expect(hasEnteredPropertyValues({ a: [], b: ["Acme"] })).toBe(true);
    expect(hasEnteredPropertyValues({ a: ["0"] })).toBe(true);
  });
});
