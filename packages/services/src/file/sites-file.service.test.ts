/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { isAssetId } from "./asset-id";
import { SitesFileService } from "./sites-file.service";

const ASSET_ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6";

afterEach(() => vi.restoreAllMocks());

describe("isAssetId", () => {
  it("accepts a UUID in either case", () => {
    expect(isAssetId(ASSET_ID)).toBe(true);
    expect(isAssetId(ASSET_ID.toUpperCase())).toBe(true);
  });

  it.each(["", "..", "../../users/me", `${ASSET_ID}/`, `${ASSET_ID}/../x`, ` ${ASSET_ID}`, null, undefined, 1])(
    "refuses %j",
    (value) => {
      expect(isAssetId(value)).toBe(false);
    }
  );
});

describe("SitesFileService.restoreNewAsset", () => {
  it.each(["..", "../../users/me", "a\\..\\b", "https://cdn.example/ws-id/not-a-uuid", "%2e%2e"])(
    "sends no request for %j",
    async (src) => {
      const service = new SitesFileService();
      const post = vi.spyOn(service, "post").mockResolvedValue({ data: undefined } as never);

      await expect(service.restoreNewAsset("anchor", src)).rejects.toThrow("Invalid asset id");
      expect(post).not.toHaveBeenCalled();
    }
  );

  it("restores an asset id", async () => {
    const service = new SitesFileService();
    const post = vi.spyOn(service, "post").mockResolvedValue({ data: undefined } as never);

    await service.restoreNewAsset("anchor", ASSET_ID);
    expect(post).toHaveBeenCalledWith(`/api/public/assets/v2/anchor/anchor/restore/${ASSET_ID}/`);
  });
});
