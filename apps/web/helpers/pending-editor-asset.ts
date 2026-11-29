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

/** An image uploaded by a create dialog, and the project it is held in. */
export type TPendingEditorAsset = { assetId: string; projectId: string };

/**
 * The ids to bind to a record created in ``projectId``. A pending image binds
 * only in its own project, so images still held in another one are left out.
 */
export const pendingAssetIdsInProject = (assets: TPendingEditorAsset[], projectId: string | null | undefined) =>
  projectId ? [...new Set(assets.filter((asset) => asset.projectId === projectId).map((asset) => asset.assetId))] : [];

const IMAGE_TAG = /<image-component\b[^>]*>(?:<\/image-component>)?/g;
const srcOf = (tag: string) => /\ssrc="([^"]*)"/.exec(tag)?.[1];

/** The asset ids the description's images point at. */
export const embeddedEditorAssetIds = (html: string | null | undefined) =>
  new Set([...(html ?? "").matchAll(IMAGE_TAG)].map(([tag]) => srcOf(tag)).filter((src): src is string => !!src));

const ASSET_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Re-points the description's images: an id mapped to a new asset id gets that
 * src, an id mapped to null (or to anything that is not an asset id) loses its
 * image. Everything else is left as it is. Only a UUID is ever written into a
 * src, and only the map's own entries are consulted.
 */
export const replaceEditorAssetSources = (html: string, replacements: Record<string, string | null>) => {
  const lookup = new Map(Object.entries(replacements));
  return html.replace(IMAGE_TAG, (tag) => {
    const src = srcOf(tag);
    if (!src || !lookup.has(src)) return tag;
    const next = lookup.get(src);
    return next && ASSET_ID.test(next) ? tag.replace(`src="${src}"`, `src="${next}"`) : "";
  });
};

/**
 * Whether a save from the create dialog has to wait: an image still uploading
 * has no id to bind yet, and one being copied into a newly chosen project is not
 * yet in the description or the bind list.
 */
export const isEditorAssetWorkPending = ({
  uploadStatus,
  isRelocatingAssets,
}: {
  uploadStatus: Record<string, unknown>;
  isRelocatingAssets: boolean;
}) => isRelocatingAssets || Object.keys(uploadStatus).length > 0;

/**
 * Moves the dialog's pending images into the project it now creates in. Each
 * image the description still shows that is held in another project is
 * duplicated into ``toProjectId``; one that cannot be duplicated is dropped from
 * the description rather than left pointing at a project it will never bind in.
 * Returns the images now held for the dialog and the replacements to apply.
 */
export const relocatePendingEditorAssets = async ({
  assets,
  html,
  toProjectId,
  duplicate,
}: {
  assets: TPendingEditorAsset[];
  html: string | null | undefined;
  toProjectId: string;
  duplicate: (assetId: string, projectId: string) => Promise<string>;
}): Promise<{ assets: TPendingEditorAsset[]; replacements: Record<string, string | null> }> => {
  const shown = embeddedEditorAssetIds(html);
  const kept = assets.filter((asset) => asset.projectId === toProjectId);
  const toMove = [
    ...new Set(
      assets
        .filter((asset) => asset.projectId !== toProjectId && shown.has(asset.assetId))
        .map((asset) => asset.assetId)
    ),
  ];
  const results = await Promise.allSettled(toMove.map((assetId) => duplicate(assetId, toProjectId)));
  const replacements: Record<string, string | null> = {};
  results.forEach((result, index) => {
    const assetId = toMove[index];
    if (result.status === "fulfilled") {
      replacements[assetId] = result.value;
      kept.push({ assetId: result.value, projectId: toProjectId });
    } else {
      replacements[assetId] = null;
    }
  });
  return { assets: kept, replacements };
};

type TBulkAssetBinder = {
  updateBulkProjectAssetsUploadStatus: (
    workspaceSlug: string,
    projectId: string,
    entityId: string,
    data: { asset_ids: string[] }
  ) => Promise<void>;
};

/**
 * Binds the images uploaded before a record existed to it, once it is created,
 * retrying once. Returns whether a binding was requested: nothing is sent
 * without a created record or without images. A second failure is thrown for
 * the caller to report.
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
  const bind = () =>
    fileService.updateBulkProjectAssetsUploadStatus(workspaceSlug, projectId, entityId, { asset_ids: assetIds });
  try {
    await bind();
  } catch {
    await bind();
  }
  return true;
};
