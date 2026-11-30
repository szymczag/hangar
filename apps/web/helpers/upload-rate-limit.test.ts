/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { AxiosHeaders } from "axios";
import { describe, expect, it } from "vitest";
import {
  getUploadRateLimit,
  getUploadRateLimitMessage,
  PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY,
  parseRetryAfterSeconds,
  toUploadServiceError,
  UPLOAD_RATE_LIMITED_KEY,
  UploadRateLimitError,
} from "./upload-rate-limit";

const NOW = Date.parse("2026-11-30T12:00:00Z");
const FALLBACK = "Page could not be duplicated. Please try again later.";
const BODY = { error_code: 5900, error_message: "RATE_LIMIT_EXCEEDED" };

const axiosError = (status: number, headers: unknown = {}, data: unknown = BODY) => ({
  isAxiosError: true,
  response: { status, headers, data },
});

const t = (key: string, params?: Record<string, unknown>) => (params ? `${key}:${JSON.stringify(params)}` : key);

const message = (error: unknown, overBudgetKey?: string) =>
  getUploadRateLimitMessage(error, { t, fallback: FALLBACK, overBudgetKey, now: NOW });

describe("toUploadServiceError", () => {
  it("keeps the body for every status but 429, as the services did", () => {
    expect(toUploadServiceError(axiosError(400, {}, { detail: "Bad" }))).toEqual({ detail: "Bad" });
    expect(toUploadServiceError(axiosError(403, {}, { error: "Permission denied" }))).toEqual({
      error: "Permission denied",
    });
    expect(toUploadServiceError(new Error("network"))).toBeUndefined();
    expect(toUploadServiceError(undefined)).toBeUndefined();
  });

  it("turns a 429 into an UploadRateLimitError with the header and the body", () => {
    const error = toUploadServiceError(axiosError(429, { "retry-after": "17" }));
    expect(error).toBeInstanceOf(UploadRateLimitError);
    expect(error).toMatchObject({ status: 429, retryAfter: "17", data: BODY });
  });

  it("reads the header from AxiosHeaders and from a plain object in any case", () => {
    const headers = new AxiosHeaders();
    headers.set("Retry-After", "5");
    expect(toUploadServiceError(axiosError(429, headers))).toMatchObject({ retryAfter: "5" });
    expect(toUploadServiceError(axiosError(429, { "Retry-After": 8 }))).toMatchObject({ retryAfter: "8" });
  });

  it("records a missing header as undefined", () => {
    expect(toUploadServiceError(axiosError(429, {}))).toMatchObject({ retryAfter: undefined });
    expect(toUploadServiceError(axiosError(429, new AxiosHeaders()))).toMatchObject({ retryAfter: undefined });
    expect(toUploadServiceError(axiosError(429, undefined))).toMatchObject({ retryAfter: undefined });
  });
});

describe("parseRetryAfterSeconds", () => {
  it("rounds delay-seconds up and never returns less than one", () => {
    expect(parseRetryAfterSeconds("30", NOW)).toBe(30);
    expect(parseRetryAfterSeconds(" 2.1 ", NOW)).toBe(3);
    expect(parseRetryAfterSeconds("0", NOW)).toBe(1);
  });

  it("reads an HTTP date relative to now", () => {
    expect(parseRetryAfterSeconds("Mon, 30 Nov 2026 12:00:42 GMT", NOW)).toBe(42);
    expect(parseRetryAfterSeconds("Mon, 30 Nov 2026 11:59:00 GMT", NOW)).toBe(1);
  });

  it("rejects values it cannot read", () => {
    expect(parseRetryAfterSeconds("", NOW)).toBeUndefined();
    expect(parseRetryAfterSeconds("-5", NOW)).toBeUndefined();
    expect(parseRetryAfterSeconds("soon", NOW)).toBeUndefined();
  });
});

describe("getUploadRateLimit", () => {
  it("tells a request over the whole budget from one that has to wait", () => {
    expect(getUploadRateLimit(new UploadRateLimitError(undefined, BODY), NOW)).toEqual({ kind: "over_budget" });
    expect(getUploadRateLimit(new UploadRateLimitError("12", BODY), NOW)).toEqual({ kind: "retry_after", seconds: 12 });
  });

  it("ignores other errors and an unreadable header", () => {
    expect(getUploadRateLimit(BODY, NOW)).toBeUndefined();
    expect(getUploadRateLimit(axiosError(429), NOW)).toBeUndefined();
    expect(getUploadRateLimit(new UploadRateLimitError("later", BODY), NOW)).toBeUndefined();
  });
});

describe("getUploadRateLimitMessage", () => {
  it("names the image count when the page could never be copied", () => {
    const error = toUploadServiceError(axiosError(429, {}));
    expect(message(error, PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY)).toBe(PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY);
  });

  it("keeps the fallback for an over-budget refusal when the caller has no message for it", () => {
    expect(message(toUploadServiceError(axiosError(429, {})))).toBe(FALLBACK);
  });

  it("says how long to wait, rounded up", () => {
    const error = toUploadServiceError(axiosError(429, { "retry-after": "4.2" }));
    expect(message(error, PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY)).toBe(`${UPLOAD_RATE_LIMITED_KEY}:{"seconds":5}`);
    expect(message(error)).toBe(`${UPLOAD_RATE_LIMITED_KEY}:{"seconds":5}`);
  });

  it("leaves every other error as it was", () => {
    expect(message(toUploadServiceError(axiosError(500, {}, { error: "boom" })))).toBe(FALLBACK);
    expect(message(toUploadServiceError(axiosError(429, { "retry-after": "?" })))).toBe(FALLBACK);
    expect(message(undefined, PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY)).toBe(FALLBACK);
  });
});
