/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { readFileSync } from "node:fs";
import { getAssetIdFromUrl as servicesGetAssetIdFromUrl } from "@plane/services";
import { getAssetIdFromUrl as utilsGetAssetIdFromUrl } from "@plane/utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import { FileService } from "./file.service";

const WORKSPACE_ID = "0b7f5c1e-3f0a-4d4b-9a51-6a7c2e8f9d10";
const LEGACY_KEY = "1f0e2d3c4b5a69788796a5b4c3d2e1f0-image.png";
const LEGACY_SRC = `https://cdn.example/${WORKSPACE_ID}/${LEGACY_KEY}`;

// Editor image sources are stored document content. None of these holds a plain legacy asset key.
const CRAFTED_SRCS = [
  "https://cdn.example/ws-id/..",
  "https://cdn.example/ws-id/a\\..\\..\\users\\me",
  "https://cdn.example/ws-id/..%2f..%2fusers%2fme",
  "https://cdn.example/ws-id/%2e%2e/%2e%2e/users/me",
  "https://cdn.example/ws-id/a%5C..%5Cb",
  "https://cdn.example/",
  "httpx://cdn.example/ws-id/key",
];

const requests = (service: FileService) => ({
  delete: vi.spyOn(service, "delete").mockResolvedValue({ status: 204 } as never),
  get: vi.spyOn(service, "get").mockResolvedValue({ data: { exists: true } } as never),
  post: vi.spyOn(service, "post").mockResolvedValue({ data: undefined } as never),
});

afterEach(() => vi.restoreAllMocks());

describe("FileService legacy editor assets", () => {
  it.each(CRAFTED_SRCS)("sends no request to delete or restore %j", async (src) => {
    const service = new FileService();
    const spies = requests(service);

    await service.deleteOldWorkspaceAsset(WORKSPACE_ID, src);
    await service.deleteOldUserAsset(src);
    await service.restoreOldEditorAsset(WORKSPACE_ID, src);

    expect(spies.delete).not.toHaveBeenCalled();
    expect(spies.post).not.toHaveBeenCalled();
  });

  it("deletes and restores a legacy asset by its key", async () => {
    const service = new FileService();
    const spies = requests(service);

    await service.deleteOldWorkspaceAsset(WORKSPACE_ID, `${LEGACY_SRC}?v=1#top`);
    await service.restoreOldEditorAsset(WORKSPACE_ID, LEGACY_SRC);

    expect(spies.delete).toHaveBeenCalledWith(`/api/workspaces/file-assets/${WORKSPACE_ID}/${LEGACY_KEY}/`);
    expect(spies.post).toHaveBeenCalledWith(`/api/workspaces/file-assets/${WORKSPACE_ID}/${LEGACY_KEY}/restore/`);
  });

  it("deletes only an asset id", async () => {
    const service = new FileService();
    const spies = requests(service);

    await expect(service.deleteWorkspaceAsset("ws", "../../users/me")).rejects.toThrow("Invalid asset id");
    await expect(service.deleteUserAsset("..")).rejects.toThrow("Invalid asset id");
    expect(spies.delete).not.toHaveBeenCalled();

    await service.deleteWorkspaceAsset("ws", WORKSPACE_ID);
    expect(spies.delete).toHaveBeenCalledWith(`/api/assets/v2/workspaces/ws/${WORKSPACE_ID}/`);
  });

  it("checks only an asset id", async () => {
    const service = new FileService();
    const spies = requests(service);

    await expect(service.checkIfAssetExists("ws", "../../users/me")).rejects.toThrow("Invalid asset id");
    expect(spies.get).not.toHaveBeenCalled();

    await service.checkIfAssetExists("ws", WORKSPACE_ID);
    expect(spies.get).toHaveBeenCalledWith(`/api/assets/v2/workspaces/ws/check/${WORKSPACE_ID}/`);
  });
});

// @plane/services cannot depend on @plane/utils, so each keeps a copy of the parser and of
// isAssetId. They must not drift.
describe("getAssetIdFromUrl copies", () => {
  const source = (path: string) => {
    const text = readFileSync(new URL(path, import.meta.url), "utf8");
    return /\nexport const getAssetIdFromUrl = [\s\S]*?\n};\n/.exec(text)?.[0];
  };

  it("are the same code", () => {
    const utilsCopy = source("../../../packages/utils/src/file.ts");
    expect(utilsCopy).toBeDefined();
    expect(source("../../../packages/services/src/file/helper.ts")).toBe(utilsCopy);
  });

  it.each([LEGACY_SRC, `${LEGACY_SRC}/`, ...CRAFTED_SRCS])("agree on %j", (src) => {
    expect(servicesGetAssetIdFromUrl(src)).toBe(utilsGetAssetIdFromUrl(src));
  });
});

describe("isAssetId copies", () => {
  const source = (path: string) => {
    const text = readFileSync(new URL(path, import.meta.url), "utf8");
    return [/\nconst ASSET_ID_REGEX = .*\n/, /\nexport const isAssetId = .*\n/].map(
      (pattern) => pattern.exec(text)?.[0]
    );
  };

  it("are the same code", () => {
    const utilsCopy = source("../../../packages/utils/src/asset-id.ts");
    expect(utilsCopy.every(Boolean)).toBe(true);
    expect(source("../../../packages/services/src/file/asset-id.ts")).toEqual(utilsCopy);
  });
});
