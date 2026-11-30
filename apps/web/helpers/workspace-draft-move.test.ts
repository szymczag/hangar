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
  isDraftChangedError,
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

  it("carries the property values inline, for the server to write with the work item", () => {
    const values = { "prop-1": ["Acme"], "prop-2": [] };
    expect(buildDraftToIssuePayload(draft(), {}, values)).toHaveProperty("property_values", values);
  });

  it("sends no property values key when the dialog has none to send", () => {
    expect(buildDraftToIssuePayload(draft(), {})).not.toHaveProperty("property_values");
  });
});

describe("moveWorkspaceDraftToProject", () => {
  it("converts once, with the property values inline, and writes nothing under the draft's id", async () => {
    const moveIssue = vi.fn(async () => createdIssue({ type_id: "typed" }));
    const values = { "prop-1": ["Acme"] };

    const issue = await moveWorkspaceDraftToProject({
      draft: draft({ type_id: "typed" }),
      formValues: { name: "Renamed" },
      propertyValues: values,
      moveIssue,
    });

    expect(issue).toEqual(createdIssue({ type_id: "typed" }));
    expect(moveIssue).toHaveBeenCalledTimes(1);
    expect(moveIssue).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Renamed", type_id: "typed", property_values: values })
    );
  });

  it("leaves an empty type out, so the server applies the project default it validates against", async () => {
    const moveIssue = vi.fn(async () => createdIssue());
    await moveWorkspaceDraftToProject({ draft: draft(), formValues: { type_id: null }, propertyValues: {}, moveIssue });
    expect(moveIssue).toHaveBeenCalledWith(expect.not.objectContaining({ type_id: null }));
    expect(moveIssue).toHaveBeenCalledWith(expect.objectContaining({ property_values: {} }));
  });

  it("rejects when the server refuses the values, so the draft is kept", async () => {
    const refusal = { status: 400, data: { property_values: ["Required properties missing: ['Customer']"] } };
    await expect(
      moveWorkspaceDraftToProject({
        draft: draft(),
        formValues: {},
        propertyValues: {},
        moveIssue: async () => Promise.reject(refusal),
      })
    ).rejects.toEqual(refusal);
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

describe("isDraftChangedError", () => {
  it("recognises the 409 draft-to-issue answers when the draft changed under the move", () => {
    expect(isDraftChangedError({ status: 409, data: { error: "The draft changed." } })).toBe(true);
  });

  it("leaves every other failure to the generic message", () => {
    expect(isDraftChangedError({ status: 404 })).toBe(false);
    expect(isDraftChangedError({ status: 400, data: { property_values: ["missing"] } })).toBe(false);
    expect(isDraftChangedError(undefined)).toBe(false);
    expect(isDraftChangedError("409")).toBe(false);
  });
});
