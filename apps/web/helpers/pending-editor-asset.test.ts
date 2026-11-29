/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * An image pasted into the description of a work item or intake item that is
 * still being created has no record to belong to. It used to be uploaded with an
 * empty entity_identifier, which the asset API refuses with 400, so the paste
 * failed. It is now uploaded without an entity, held as the uploader's pending
 * image of the project, and bound to the record once it is created; a saved
 * record still names itself.
 */

import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EFileAssetType } from "@plane/types";

import {
  bindPendingEditorAssets,
  descriptionAssetEntity,
  embeddedEditorAssetIds,
  isEditorAssetWorkPending,
  pendingAssetIdsInProject,
  relocatePendingEditorAssets,
  replaceEditorAssetSources,
} from "./pending-editor-asset";

const here = path.dirname(fileURLToPath(import.meta.url));
const source = (file: string) => readFileSync(path.join(here, file), "utf8");

describe("descriptionAssetEntity", () => {
  it("names a saved record", () => {
    expect(descriptionAssetEntity(EFileAssetType.ISSUE_DESCRIPTION, "issue-1")).toEqual({
      entity_identifier: "issue-1",
      entity_type: EFileAssetType.ISSUE_DESCRIPTION,
    });
  });

  it.each([undefined, null, ""])("leaves the identifier out, never empty, before the record exists (%s)", (id) => {
    const data = descriptionAssetEntity(EFileAssetType.DRAFT_ISSUE_DESCRIPTION, id);

    expect(data).toEqual({ entity_type: EFileAssetType.DRAFT_ISSUE_DESCRIPTION });
    expect("entity_identifier" in data).toBe(false);
    // The request body is JSON; the field must not reach it at all.
    expect(JSON.stringify(data)).not.toContain("entity_identifier");
  });
});

describe("bindPendingEditorAssets", () => {
  const fileService = { updateBulkProjectAssetsUploadStatus: vi.fn() };

  beforeEach(() => {
    fileService.updateBulkProjectAssetsUploadStatus.mockReset().mockResolvedValue(undefined);
  });

  it("binds the uploaded images to the created record", async () => {
    const bound = await bindPendingEditorAssets({
      fileService,
      workspaceSlug: "acme",
      projectId: "project-1",
      entityId: "issue-1",
      assetIds: ["asset-1", "asset-2"],
    });

    expect(bound).toBe(true);
    expect(fileService.updateBulkProjectAssetsUploadStatus).toHaveBeenCalledWith("acme", "project-1", "issue-1", {
      asset_ids: ["asset-1", "asset-2"],
    });
  });

  it.each([
    ["no created record", { entityId: undefined }],
    ["an empty record id", { entityId: "" }],
    ["no project", { projectId: undefined }],
    ["no workspace", { workspaceSlug: undefined }],
    ["no images", { assetIds: [] }],
  ])("sends nothing with %s", async (_label, override) => {
    const bound = await bindPendingEditorAssets({
      fileService,
      workspaceSlug: "acme",
      projectId: "project-1",
      entityId: "issue-1",
      assetIds: ["asset-1"],
      ...override,
    });

    expect(bound).toBe(false);
    expect(fileService.updateBulkProjectAssetsUploadStatus).not.toHaveBeenCalled();
  });

  it("retries a failed binding once", async () => {
    fileService.updateBulkProjectAssetsUploadStatus.mockRejectedValueOnce(new Error("503"));

    const bound = await bindPendingEditorAssets({
      fileService,
      workspaceSlug: "acme",
      projectId: "project-1",
      entityId: "issue-1",
      assetIds: ["asset-1"],
    });

    expect(bound).toBe(true);
    expect(fileService.updateBulkProjectAssetsUploadStatus).toHaveBeenCalledTimes(2);
  });

  it("lets a second failure reach the caller", async () => {
    fileService.updateBulkProjectAssetsUploadStatus.mockRejectedValue(new Error("404"));

    await expect(
      bindPendingEditorAssets({
        fileService,
        workspaceSlug: "acme",
        projectId: "project-1",
        entityId: "issue-1",
        assetIds: ["asset-1"],
      })
    ).rejects.toThrow("404");
    expect(fileService.updateBulkProjectAssetsUploadStatus).toHaveBeenCalledTimes(2);
  });
});

const image = (src: string) => `<image-component src="${src}" width="35%" aspectratio="1"></image-component>`;

describe("pendingAssetIdsInProject", () => {
  it("binds only the images held in the record's project", () => {
    const assets = [
      { assetId: "a", projectId: "p1" },
      { assetId: "b", projectId: "p2" },
      { assetId: "a", projectId: "p1" },
    ];

    expect(pendingAssetIdsInProject(assets, "p1")).toEqual(["a"]);
    expect(pendingAssetIdsInProject(assets, "p2")).toEqual(["b"]);
    expect(pendingAssetIdsInProject(assets, undefined)).toEqual([]);
  });
});

const NEW_ID = "0b6f2b4e-6c39-4f0a-9c1e-2d6a7f3b9e01";

describe("replaceEditorAssetSources", () => {
  it("re-points a copied image and drops one that could not be copied", () => {
    const html = `<p>x</p>${image("old-1")}${image("old-2")}${image("kept")}`;

    const next = replaceEditorAssetSources(html, { "old-1": NEW_ID, "old-2": null });

    expect(embeddedEditorAssetIds(next)).toEqual(new Set([NEW_ID, "kept"]));
    expect(next).toContain(`<image-component src="${NEW_ID}" width="35%" aspectratio="1"></image-component>`);
    expect(next).toContain("<p>x</p>");
  });

  it("never writes anything but an asset id into a src", () => {
    const html = image("old-1");

    expect(replaceEditorAssetSources(html, { "old-1": '" onerror="x' })).toBe("");
    expect(replaceEditorAssetSources(html, { "old-1": "not-an-id" })).toBe("");
  });

  it("consults only the map's own entries", () => {
    const html = `${image("toString")}${image("__proto__")}${image("constructor")}`;

    expect(replaceEditorAssetSources(html, {})).toBe(html);
  });
});

describe("isEditorAssetWorkPending", () => {
  it("waits for uploads and for copies into a new project", () => {
    expect(isEditorAssetWorkPending({ uploadStatus: {}, isRelocatingAssets: false })).toBe(false);
    expect(isEditorAssetWorkPending({ uploadStatus: { "block-1": 40 }, isRelocatingAssets: false })).toBe(true);
    expect(isEditorAssetWorkPending({ uploadStatus: {}, isRelocatingAssets: true })).toBe(true);
  });
});

describe("relocatePendingEditorAssets", () => {
  it("copies the images the description shows into the new project", async () => {
    const duplicate = vi.fn(async (_assetId: string, _projectId: string) => NEW_ID);

    const result = await relocatePendingEditorAssets({
      assets: [
        { assetId: "shown", projectId: "p1" },
        { assetId: "removed-from-text", projectId: "p1" },
        { assetId: "already-there", projectId: "p2" },
      ],
      html: `${image("shown")}${image("already-there")}`,
      toProjectId: "p2",
      duplicate,
    });

    expect(duplicate).toHaveBeenCalledTimes(1);
    expect(duplicate).toHaveBeenCalledWith("shown", "p2");
    expect(result.replacements).toEqual({ shown: NEW_ID });
    expect(new Set(pendingAssetIdsInProject(result.assets, "p2"))).toEqual(new Set(["already-there", NEW_ID]));
    expect(pendingAssetIdsInProject(result.assets, "p1")).toEqual([]);
  });

  it("drops an image that cannot be copied", async () => {
    const result = await relocatePendingEditorAssets({
      assets: [{ assetId: "shown", projectId: "p1" }],
      html: image("shown"),
      toProjectId: "p2",
      duplicate: async () => {
        throw new Error("404");
      },
    });

    expect(result.replacements).toEqual({ shown: null });
    expect(result.assets).toEqual([]);
    expect(replaceEditorAssetSources(image("shown"), result.replacements)).toBe("");
  });
});

describe("create dialogs", () => {
  it.each([
    "../components/issues/issue-modal/components/description-editor.tsx",
    "../components/inbox/modals/create-modal/issue-description.tsx",
  ])("%s uploads description images through the helper, never with an empty id", (file) => {
    const text = source(file);
    expect(text).toMatch(/data:\s*descriptionAssetEntity\(/);
    expect(text).not.toMatch(/entity_identifier:[^,\n]*\?\?\s*""/);
  });

  it("refuses every draft save path while images upload or are copied", () => {
    const layout = source("../components/issues/issue-modal/draft-issue-layout.tsx");
    expect(layout).toMatch(
      /isEditorAssetWorkPending\(\{ uploadStatus: assetsUploadPercentage, isRelocatingAssets \}\)/
    );
    // The discard dialog's save and save-and-close both go through the guard.
    expect(layout).toMatch(/const handleCreateDraftIssue = async \(\) => \{[^}]*refuseWhileUploading\(\)/);
    expect(layout).toMatch(/const handleDraftAndClose = \(\) => \{[\s\S]*?if \(refuseWhileUploading\(\)\) return;/);
    expect(source("../components/issues/issue-modal/base.tsx")).toMatch(
      /isRelocatingAssets=\{relocationsInFlight > 0\}/
    );
  });

  it("saves a draft from the dialog with its images bound", () => {
    expect(source("../components/issues/issue-modal/draft-issue-layout.tsx")).toMatch(/await onDraftCreated\?\.\(/);
    expect(source("../components/issues/issue-modal/base.tsx")).toMatch(/onDraftCreated=\{bindDialogAssets\}/);
  });

  it.each(["../components/issues/issue-modal/base.tsx", "../components/inbox/modals/create-modal/create-root.tsx"])(
    "%s binds the images to the created record through the helper",
    (file) => {
      const text = source(file);
      expect(text).toMatch(/bindPendingEditorAssets\(/);
      expect(text).not.toMatch(/updateBulkProjectAssetsUploadStatus\(/);
      // A binding that still fails after its retry is a visible warning.
      expect(text).toMatch(/type: "warning"[^}]*t\("editor_images_not_attached"\)/);
    }
  );
});
