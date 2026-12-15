/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { SitesFileService } from "@plane/services";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getEditorFileHandlers } from "./editor.helper";

const { setToast } = vi.hoisted(() => ({ setToast: vi.fn() }));
vi.mock("@plane/blocks/toast", () => ({ setToast }));

const WORKSPACE_ID = "0b7f5c1e-3f0a-4d4b-9a51-6a7c2e8f9d10";
const LEGACY_KEY = "1f0e2d3c4b5a69788796a5b4c3d2e1f0-image.png";

const handlers = () =>
  getEditorFileHandlers({
    anchor: "anchor",
    uploadFile: vi.fn(),
    workspaceId: WORKSPACE_ID,
    t: (key: string) => `t:${key}`,
  });

const requests = () => ({
  delete: vi.spyOn(SitesFileService.prototype, "delete").mockResolvedValue({ status: 204 } as never),
  post: vi.spyOn(SitesFileService.prototype, "post").mockResolvedValue({ data: undefined } as never),
});

afterEach(() => vi.restoreAllMocks());

describe("space editor file handlers", () => {
  it.each([
    "https://cdn.example/ws-id/..",
    "https://cdn.example/ws-id/a\\..\\..\\users\\me",
    "https://cdn.example/ws-id/..%2f..%2fusers%2fme",
    "https://cdn.example/ws-id/%2e%2e/%2e%2e/users/me",
    "http://cdn.example/",
  ])("send no request to delete or restore the legacy src %j", async (src) => {
    const spies = requests();
    const { delete: deleteAsset, restore } = handlers();

    await deleteAsset(src);
    await restore(src);

    expect(spies.delete).not.toHaveBeenCalled();
    expect(spies.post).not.toHaveBeenCalled();
  });

  it("delete and restore a legacy src by its key", async () => {
    const spies = requests();
    const { delete: deleteAsset, restore } = handlers();
    const src = `https://cdn.example/${WORKSPACE_ID}/${LEGACY_KEY}`;

    await deleteAsset(src);
    await restore(src);

    expect(spies.delete).toHaveBeenCalledWith(`/api/workspaces/file-assets/${WORKSPACE_ID}/${LEGACY_KEY}/`);
    expect(spies.post).toHaveBeenCalledWith(`/api/workspaces/file-assets/${WORKSPACE_ID}/${LEGACY_KEY}/restore/`);
  });

  it("shows a translated error toast when an editor upload fails", () => {
    setToast.mockClear();
    const { onUploadError } = handlers();

    onUploadError?.(new Error("Asset upload failed."));

    expect(setToast).toHaveBeenCalledTimes(1);
    expect(setToast).toHaveBeenCalledWith({
      type: "error",
      title: "t:imageComponent.errors.upload_failed.title",
      message: "t:imageComponent.errors.upload_failed.description",
    });
  });
});
