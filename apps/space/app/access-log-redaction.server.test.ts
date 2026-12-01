/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { EventEmitter } from "node:events";
import {
  createAccessLogCloseListener,
  createAccessLogRedactionListener,
  loggableUrl,
} from "./access-log-redaction.server";

describe("loggableUrl", () => {
  it.each([
    ["/spaces/accounts/reset-password/?uidb64=MQ&token=abc-123&email=a%40b.c", "/spaces/accounts/reset-password/"],
    ["/spaces/accounts/reset-password?token=abc-123", "/spaces/accounts/reset-password"],
    ["/spaces/accounts/reset-password/MQ/abc-123/", "/spaces/accounts/reset-password/[redacted]"],
    ["/spaces/Reset-Password/MQ/abc-123", "/spaces/Reset-Password/[redacted]"],
    ["/spaces/issues/abc?peekId=1#x", "/spaces/issues/abc"],
    ["/spaces/?next_path=/issues/abc", "/spaces/"],
    ["/spaces/assets/app.js", "/spaces/assets/app.js"],
    [undefined, ""],
  ])("logs %s as %s", (url, expected) => {
    expect(loggableUrl(url)).toBe(expected);
  });
});

describe("createAccessLogRedactionListener", () => {
  it("rewrites the URL morgan reads once the response has finished", () => {
    const request = {
      url: "/spaces/accounts/reset-password/?uidb64=MQ&token=abc-123",
      originalUrl: "/spaces/accounts/reset-password/?uidb64=MQ&token=abc-123",
    };
    createAccessLogRedactionListener()({ request, response: {} });
    expect(request.originalUrl).toBe("/spaces/accounts/reset-password/");
    expect(request.url).toBe("/spaces/accounts/reset-password/");
  });

  it("never throws", () => {
    expect(() => createAccessLogRedactionListener()(undefined)).not.toThrow();
  });
});

describe("createAccessLogCloseListener", () => {
  it("rewrites the URL when the response closes, as for a request the client aborted", () => {
    const request = {
      url: "/spaces/accounts/reset-password/?token=abc-123",
      originalUrl: undefined as string | undefined,
    };
    const response = new EventEmitter();
    createAccessLogCloseListener()({ request, response });
    // Still the full address while the request is handled.
    expect(request.url).toBe("/spaces/accounts/reset-password/?token=abc-123");
    response.emit("close");
    expect(request.originalUrl).toBe("/spaces/accounts/reset-password/");
    expect(request.url).toBe("/spaces/accounts/reset-password/");
  });

  it("never throws", () => {
    expect(() => createAccessLogCloseListener()(undefined)).not.toThrow();
  });
});
