/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";

import { isEmptyHtmlString, sanitizeHTML, stripAndTruncateHTML } from "./string";

describe("sanitizeHTML", () => {
  it("removes every tag and trims the text", () => {
    expect(sanitizeHTML("  <h1>Title</h1><p>Some <strong>bold</strong> text</p>  ")).toBe("TitleSome bold text");
  });

  it("drops script and style content", () => {
    expect(sanitizeHTML("<p>a</p><script>alert(1)</script><style>p{}</style>")).toBe("a");
  });

  it("drops SVG animation elements together with their attributes", () => {
    const html =
      '<svg><a><animate attributeName="xlink:href:x" values="javascript:alert(1)" /><text>t</text></a></svg>';
    expect(sanitizeHTML(html)).not.toMatch(/javascript:|attributeName|animate/i);
  });

  it("handles deeply nested markup", () => {
    const depth = 5000;
    const html = "<div>".repeat(depth) + "deep" + "</div>".repeat(depth);
    expect(sanitizeHTML(html)).toBe("deep");
  });
});

describe("stripAndTruncateHTML", () => {
  it("truncates the extracted text", () => {
    expect(stripAndTruncateHTML("<p>abcdefghij</p>", 5)).toBe("abcde...");
  });
});

describe("isEmptyHtmlString", () => {
  it("treats markup without text as empty", () => {
    expect(isEmptyHtmlString("<p> </p><br />")).toBe(true);
  });

  it("keeps allowed tags", () => {
    expect(isEmptyHtmlString('<img src="x" />', ["img"])).toBe(false);
    expect(isEmptyHtmlString('<img src="x" />')).toBe(true);
  });
});
