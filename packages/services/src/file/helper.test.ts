/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { getAssetIdFromUrl, getFileMetaDataForUpload } from "./helper";

describe("getAssetIdFromUrl", () => {
  it.each([
    ["https://cdn.example/ws-id/abc-image.png", "abc-image.png"],
    ["https://cdn.example/ws-id/image.png?id=5614&token=xyz", "image.png"],
    ["https://cdn.example/ws-id/10315?size=medium", "10315"],
    ["https://cdn.example/ws-id/thumb.png#frag", "thumb.png"],
    ["https://cdn.example/ws-id/image.png/?id=5614", "image.png"],
    ["asset-uuid", "asset-uuid"],
  ])("extracts asset id from %j", (input, expected) => {
    expect(getAssetIdFromUrl(input)).toBe(expected);
  });

  // The key is placed in an API path, so anything but one plain path segment of an http(s) URL yields no key.
  it.each([
    [
      "https://cdn.example/ws-id/1f0e2d3c4b5a69788796a5b4c3d2e1f0-image.png",
      "1f0e2d3c4b5a69788796a5b4c3d2e1f0-image.png",
    ],
    ["http://cdn.example/ws-id/abc-image.png/", "abc-image.png"],
    ["https://cdn.example/ws-id/abc%20image.png", "abc%20image.png"],
    ["https://cdn.example/ws-id/abc-image.png?next=/api/other/#/x", "abc-image.png"],
    ["https://cdn.example/ws-id/a\\b", ""],
    ["https://cdn.example/ws-id/a\\..\\b", ""],
    ["https://cdn.example/ws-id/..", ""],
    ["https://cdn.example/ws-id/../other", ""],
    ["https://cdn.example/ws-id/./key", ""],
    ["https://cdn.example/ws-id/%2e%2E/key", ""],
    ["https://cdn.example/ws-id/.%2e", ""],
    ["https://cdn.example/ws-id/a%2fb", ""],
    ["https://cdn.example/ws-id/a%2Fb", ""],
    ["https://cdn.example/ws-id/a%5cb", ""],
    ["https://cdn.example/ws-id/a%5Cb", ""],
    ["https://cdn.example/ws-id/a\tb.png", ""],
    ["https://cdn.example/ws-id/.\n./key", ""],
    ["custom://cdn.example/ws-id/key", ""],
    ["javascript:alert(1)//key", ""],
    ["data:image/png;base64,AAAA", ""],
    ["https://cdn.example", ""],
    ["https://cdn.example/", ""],
    ["https://cdn.example/ws-id//", ""],
    ["https://cdn.example/ws-id/?key", "ws-id"],
    ["https://cdn.example/ws-id/#key", "ws-id"],
    ["https://", ""],
    ["", ""],
  ])("keeps the key of %j to one plain path segment", (input, expected) => {
    expect(getAssetIdFromUrl(input)).toBe(expected);
  });
});

// Plain text has no file signature, so the type comes from the extension.
const textFile = (name: string) => new File(["plain text"], name);

describe("getFileMetaDataForUpload", () => {
  it.each([
    ["notes.txt", "text/plain"],
    ["Report.CSV", "text/csv"],
    ["readme.md", "text/markdown"],
  ])("takes the type of %j from its extension", async (name, type) => {
    await expect(getFileMetaDataForUpload(textFile(name))).resolves.toEqual({ name, size: 10, type });
  });

  it.each(["file.constructor", "file.__proto__", "file.unknown"])(
    "refuses %j, whose extension is not listed",
    async (name) => {
      await expect(getFileMetaDataForUpload(textFile(name))).rejects.toThrow("This file extension is not supported");
    }
  );
});
