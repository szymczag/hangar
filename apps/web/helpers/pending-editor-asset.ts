/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { EFileAssetType, TFileEntityInfo } from "@plane/types";

/**
 * The entity a description image is uploaded under. A saved record names itself.
 * A work item, intake item or draft still being created has no id, so its images
 * are uploaded without an entity: the API holds them as the uploader's pending
 * images of the project and binds them once the record is created. An empty
 * identifier is refused with 400, so it is left out rather than sent empty.
 */
export const descriptionAssetEntity = (
  entityType: EFileAssetType,
  entityId: string | null | undefined
): TFileEntityInfo =>
  entityId ? { entity_identifier: entityId, entity_type: entityType } : { entity_type: entityType };

type TBulkAssetBinder = {
  updateBulkProjectAssetsUploadStatus: (
    workspaceSlug: string,
    projectId: string,
    entityId: string,
    data: { asset_ids: string[] }
  ) => Promise<void>;
};

/**
 * Binds the images uploaded before a record existed to it, once it is created.
 * Returns whether a binding was requested: nothing is sent without a created
 * record or without images.
 */
export const bindPendingEditorAssets = async ({
  fileService,
  workspaceSlug,
  projectId,
  entityId,
  assetIds,
}: {
  fileService: TBulkAssetBinder;
  workspaceSlug: string | undefined;
  projectId: string | null | undefined;
  entityId: string | null | undefined;
  assetIds: string[];
}): Promise<boolean> => {
  if (!workspaceSlug || !projectId || !entityId || assetIds.length === 0) return false;
  await fileService.updateBulkProjectAssetsUploadStatus(workspaceSlug, projectId, entityId, { asset_ids: assetIds });
  return true;
};
