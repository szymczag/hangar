/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import {
  DEFAULT_FRAME_ANCESTORS,
  describeRejected,
  frameAncestorsFor,
  frameOptionsFor,
  parseFrameAncestors,
} from "./frame-ancestors";

describe("parseFrameAncestors", () => {
  it.each([
    [undefined, ["'self'"]],
    ["", ["'self'"]],
    ["  \t\n", ["'self'"]],
    ["'self'", ["'self'"]],
    ["'none'", ["'none'"]],
    ["'NONE'", ["'none'"]],
    ["'Self'  'self'", ["'self'"]],
    ["https://boards.example.com", ["https://boards.example.com"]],
    ["HTTPS://Boards.Example.COM:8443", ["https://boards.example.com:8443"]],
    ["https://*.example.com", ["https://*.example.com"]],
    ["https://192.0.2.10:443", ["https://192.0.2.10:443"]],
    ["https://localhost", ["https://localhost"]],
    [
      " 'self'\thttps://a.example.com\nhttps://b.example.com https://a.example.com ",
      ["'self'", "https://a.example.com", "https://b.example.com"],
    ],
  ])("accepts %j", (value, sources) => {
    expect(parseFrameAncestors(value)).toEqual({ sources, rejected: [] });
  });

  it.each([
    // Directive and header injection.
    ["'self'; script-src *", ["'self';", "script-src", "*"]],
    ["https://a.example.com;report-uri https://evil.example", ["https://a.example.com;report-uri"]],
    ["https://a.example.com,https://b.example.com", ["https://a.example.com,https://b.example.com"]],
    ["https://a.example.com\u0000", ["https://a.example.com\u0000"]],
    ["https://a.example.com\u000b", ["https://a.example.com\u000b"]],
    ["https://a.example.com 'self'", ["https://a.example.com 'self'"]],
    ["https://a.example.com ", ["https://a.example.com "]],
    ["'self'\r\nSet-Cookie: x=1", ["Set-Cookie:", "x=1"]],
    // Quotes other than the two keywords.
    ["'unsafe-inline'", ["'unsafe-inline'"]],
    ["'nonce-abc'", ["'nonce-abc'"]],
    ['"self"', ['"self"']],
    ["'self", ["'self"]],
    ["self", ["self"]],
    ["https://a.example.com'", ["https://a.example.com'"]],
    // Not an https origin.
    ["http://a.example.com", ["http://a.example.com"]],
    ["https:", ["https:"]],
    ["*", ["*"]],
    ["https://*", ["https://*"]],
    ["https://*.com", ["https://*.com"]],
    ["https://a.*.example.com", ["https://a.*.example.com"]],
    ["a.example.com", ["a.example.com"]],
    ["https://a.example.com/", ["https://a.example.com/"]],
    ["https://a.example.com/embed", ["https://a.example.com/embed"]],
    ["https://a.example.com?x", ["https://a.example.com?x"]],
    ["https://user@a.example.com", ["https://user@a.example.com"]],
    ["https://a.example.com:0", ["https://a.example.com:0"]],
    ["https://a.example.com:65536", ["https://a.example.com:65536"]],
    ["https://a.example.com:*", ["https://a.example.com:*"]],
    ["https://[2001:db8::1]", ["https://[2001:db8::1]"]],
    ["https://-a.example.com", ["https://-a.example.com"]],
    ["https://exämple.com", ["https://exämple.com"]],
    // Non-ASCII that lowercases to ASCII: U+212A KELVIN SIGN becomes "k".
    ["https://\u212Aexample.com", ["https://\u212Aexample.com"]],
    ["https://example.\u212A\u212A", ["https://example.\u212A\u212A"]],
    ["'\u212Aelf'", ["'\u212Aelf'"]],
    ["data:", ["data:"]],
    // 'none' is only valid alone.
    ["'none' 'self'", ["'none'"]],
    ["'none' https://a.example.com", ["'none'"]],
  ])("rejects %j as a whole and falls back to 'self'", (value, rejected) => {
    expect(parseFrameAncestors(value)).toEqual({ sources: DEFAULT_FRAME_ANCESTORS, rejected });
  });

  it("rebuilds the list from accepted tokens only", () => {
    for (const value of ["'self' https://a.example.com", "https://*.example.com:8443"]) {
      for (const source of parseFrameAncestors(value).sources) expect(source).toMatch(/^[a-z0-9'.:/*-]+$/);
    }
  });
});

describe("frameAncestorsFor", () => {
  const list = ["'self'", "https://a.example.com"];

  it("gives a board the configured list", () => {
    expect(frameAncestorsFor(list, true)).toBe("'self' https://a.example.com");
    expect(frameAncestorsFor(["'none'"], true)).toBe("'none'");
  });

  it("keeps every other page to this instance, or nobody for 'none'", () => {
    expect(frameAncestorsFor(list, false)).toBe("'self'");
    expect(frameAncestorsFor(["https://a.example.com"], false)).toBe("'self'");
    expect(frameAncestorsFor(["'self'"], false)).toBe("'self'");
    expect(frameAncestorsFor(["'none'"], false)).toBe("'none'");
  });
});

describe("frameOptionsFor", () => {
  it.each([
    [["'none'"], true, false, "DENY"],
    [["'none'"], false, false, "DENY"],
    [["'self'"], true, false, "SAMEORIGIN"],
    [["'self'", "https://a.example.com"], true, false, undefined],
    [["'self'", "https://a.example.com"], true, true, "SAMEORIGIN"],
    [["'self'", "https://a.example.com"], false, false, "SAMEORIGIN"],
  ])("%j, board %s, report-only %s: %s", (sources, embeddable, reportOnly, expected) => {
    expect(frameOptionsFor(sources, embeddable, reportOnly)).toBe(expected);
  });
});

describe("describeRejected", () => {
  it("lists at most ten tokens, then how many more", () => {
    const tokens = Array.from({ length: 13 }, (_, index) => `bad${index}`);
    const line = describeRejected(tokens);
    expect(line).toContain('"bad9"');
    expect(line).not.toContain('"bad10"');
    expect(line.endsWith(" and 3 more")).toBe(true);
    expect(describeRejected(tokens.slice(0, 10))).not.toContain("more");
  });

  it("quotes, escapes and bounds each token so a log line stays one line", () => {
    const line = describeRejected(["a\r\nb", "x y ", "z".repeat(100)]);
    expect(line).not.toMatch(/[^\x20-\x7e]/);
    expect(line).toContain(String.raw`"a\r\nb"`);
    expect(line).toContain(String.raw`"x\u{2028}y\u{a0}"`);
    expect(line).toContain(`"${"z".repeat(64)}..."`);
  });
});
