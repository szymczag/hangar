/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { FileService } from "@/services/file.service";
import { useEditorConfig } from "./use-editor-config";

// The handlers are built outside a render: useCallback returns the callback, and the store hooks
// answer with fixed values.
vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof import("react")>();
  return { ...react, useCallback: <T>(callback: T) => callback };
});
vi.mock("@/hooks/store/use-editor-asset", () => ({ useEditorAsset: () => ({ assetsUploadPercentage: {} }) }));
vi.mock("@/hooks/editor/use-extended-editor-config", () => ({
  useExtendedEditorConfig: () => ({ getExtendedEditorFileHandlers: () => ({}) }),
}));
vi.mock("@/hooks/use-file-size", () => ({ useFileSize: () => ({ maxFileSize: 1024 }) }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => `t:${key}` }) }));
const { setToast } = vi.hoisted(() => ({ setToast: vi.fn() }));
vi.mock("@plane/blocks/toast", () => ({ setToast }));

const WORKSPACE_ID = "0b7f5c1e-3f0a-4d4b-9a51-6a7c2e8f9d10";
const LEGACY_KEY = "1f0e2d3c4b5a69788796a5b4c3d2e1f0-image.png";

const handlers = () =>
  useEditorConfig().getEditorFileHandlers({
    uploadFile: vi.fn(),
    duplicateFile: vi.fn(),
    workspaceId: WORKSPACE_ID,
    workspaceSlug: "ws",
  });

const requests = () => ({
  delete: vi.spyOn(FileService.prototype, "delete").mockResolvedValue({ status: 204 } as never),
  get: vi.spyOn(FileService.prototype, "get").mockResolvedValue({ data: { exists: true } } as never),
  post: vi.spyOn(FileService.prototype, "post").mockResolvedValue({ data: undefined } as never),
});

afterEach(() => vi.restoreAllMocks());

describe("web editor file handlers", () => {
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

  it("check only an asset id", async () => {
    const spies = requests();

    await expect(handlers().checkIfAssetExists("../../users/me")).resolves.toBe(false);
    expect(spies.get).not.toHaveBeenCalled();
  });

  it("show a translated error toast when an editor upload fails", () => {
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
