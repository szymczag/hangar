/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";

import { getFileExtension, getFileName } from "./attachment";

describe("getFileName", () => {
  it.each([
    ["report.pdf", "report"],
    ["archive.tar.gz", "archive.tar"],
    ["README", "README"],
    [".env", ".env"],
    ["", ""],
  ])("returns the name of %j without its extension", (input, expected) => {
    expect(getFileName(input)).toBe(expected);
  });
});

describe("getFileExtension", () => {
  it.each([
    ["report.pdf", "pdf"],
    ["archive.tar.gz", "gz"],
    ["README", ""],
    [".env", ""],
  ])("returns the extension of %j", (input, expected) => {
    expect(getFileExtension(input)).toBe(expected);
  });
});
