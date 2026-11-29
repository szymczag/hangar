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

import { bindPendingEditorAssets, descriptionAssetEntity } from "./pending-editor-asset";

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
    expect(JSON.parse(JSON.stringify(data))).not.toHaveProperty("entity_identifier");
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

  it("lets a failed binding reach the caller", async () => {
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

  it.each(["../components/issues/issue-modal/base.tsx", "../components/inbox/modals/create-modal/create-root.tsx"])(
    "%s binds the images to the created record through the helper",
    (file) => {
      const text = source(file);
      expect(text).toMatch(/bindPendingEditorAssets\(/);
      expect(text).not.toMatch(/updateBulkProjectAssetsUploadStatus\(/);
    }
  );
});
