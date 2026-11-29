/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, describe, expect, it } from "vitest";
import { isStaticFileRequest, listStaticFiles } from "./static-file-headers.server";

const directory = mkdtempSync(join(tmpdir(), "space-static-"));
mkdirSync(join(directory, "assets"));
mkdirSync(join(directory, "favicon"));
writeFileSync(join(directory, "assets", "entry.client-abc.js"), "");
writeFileSync(join(directory, "favicon", "icon 1.png"), "");
writeFileSync(join(directory, "site.webmanifest.json"), "");

afterAll(() => rmSync(directory, { recursive: true, force: true }));

describe("listStaticFiles", () => {
  it("lists every file as a URL path relative to the client build", () => {
    expect(listStaticFiles(directory)).toEqual(
      new Set(["assets/entry.client-abc.js", "favicon/icon 1.png", "site.webmanifest.json"])
    );
  });

  it("is empty without a client build", () => {
    expect(listStaticFiles(join(directory, "missing")).size).toBe(0);
  });
});

describe("isStaticFileRequest", () => {
  const files = listStaticFiles(directory);

  it.each([
    ["GET", "/spaces/assets/entry.client-abc.js"],
    ["HEAD", "/spaces/assets/entry.client-abc.js?v=1"],
    ["GET", "/spaces/favicon/icon%201.png"],
    ["GET", "/spaces/site.webmanifest.json#x"],
  ])("%s %s is a static file", (method, url) => {
    expect(isStaticFileRequest(method, url, "/spaces/", files)).toBe(true);
  });

  it.each([
    // Reaches the request handler, which sets the headers itself.
    ["GET", "/spaces/"],
    ["GET", "/spaces/issues/0123456789abcdef"],
    ["GET", "/spaces/issues/0123456789abcdef.data"],
    ["GET", "/spaces/assets/missing.js"],
    ["POST", "/spaces/assets/entry.client-abc.js"],
    ["GET", "/assets/entry.client-abc.js"],
    ["GET", "/spaces/%E0%A4%A"],
    ["GET", undefined],
  ])("%s %s is not", (method, url) => {
    expect(isStaticFileRequest(method, url, "/spaces/", files)).toBe(false);
  });
});
