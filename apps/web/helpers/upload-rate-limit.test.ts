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
  MAX_WAIT_IN_SECONDS,
  PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY,
  parseRetryAfterSeconds,
  toUploadServiceError,
  UPLOAD_RATE_LIMITED_HOURS_KEY,
  UPLOAD_RATE_LIMITED_KEY,
  UPLOAD_RATE_LIMITED_LATER_KEY,
  UploadRateLimitError,
} from "./upload-rate-limit";

const NOW = Date.parse("2026-11-30T12:00:00Z");
const FALLBACK = "Page could not be duplicated. Please try again later.";
const BODY = { error_code: 5900, error_message: "RATE_LIMIT_EXCEEDED" };
const OVER_BUDGET = { error_code: 5901, error_message: "UPLOAD_EXCEEDS_BUDGET" };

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
  it("reads over-budget only from the API's explicit code", () => {
    expect(getUploadRateLimit(new UploadRateLimitError(undefined, OVER_BUDGET), NOW)).toEqual({ kind: "over_budget" });
    expect(getUploadRateLimit(new UploadRateLimitError(undefined, { error_code: "5901" }), NOW)).toEqual({
      kind: "over_budget",
    });
    expect(
      getUploadRateLimit(new UploadRateLimitError(undefined, { error_message: "UPLOAD_EXCEEDS_BUDGET" }), NOW)
    ).toEqual({ kind: "over_budget" });
  });

  it("does not take a missing Retry-After for over-budget", () => {
    // A proxy's 429, a stripped header or a wait DRF could not compute.
    expect(getUploadRateLimit(new UploadRateLimitError(undefined, BODY), NOW)).toEqual({ kind: "rate_limited" });
    expect(getUploadRateLimit(new UploadRateLimitError(undefined, "<html>Too Many Requests</html>"), NOW)).toEqual({
      kind: "rate_limited",
    });
    expect(getUploadRateLimit(new UploadRateLimitError(undefined, undefined), NOW)).toEqual({ kind: "rate_limited" });
  });

  it("reads the wait, and treats an unreadable one as no wait", () => {
    expect(getUploadRateLimit(new UploadRateLimitError("12", BODY), NOW)).toEqual({ kind: "retry_after", seconds: 12 });
    expect(getUploadRateLimit(new UploadRateLimitError("later", BODY), NOW)).toEqual({ kind: "rate_limited" });
  });

  it("ignores errors that are not upload-budget 429s", () => {
    expect(getUploadRateLimit(BODY, NOW)).toBeUndefined();
    expect(getUploadRateLimit(axiosError(429), NOW)).toBeUndefined();
    expect(getUploadRateLimit(undefined, NOW)).toBeUndefined();
  });
});

describe("getUploadRateLimitMessage", () => {
  it("names the image count when the API says the page could never be copied", () => {
    const error = toUploadServiceError(axiosError(429, {}, OVER_BUDGET));
    expect(message(error, PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY)).toBe(PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY);
  });

  it("keeps the fallback for an over-budget refusal when the caller has no message for it", () => {
    expect(message(toUploadServiceError(axiosError(429, {}, OVER_BUDGET)))).toBe(FALLBACK);
  });

  it("gives a 429 without a usable wait the generic message, never the image-count one", () => {
    expect(message(toUploadServiceError(axiosError(429, {})), PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY)).toBe(
      UPLOAD_RATE_LIMITED_LATER_KEY
    );
    expect(message(toUploadServiceError(axiosError(429, { "retry-after": "?" })))).toBe(UPLOAD_RATE_LIMITED_LATER_KEY);
  });

  it("says how long to wait, rounded up", () => {
    const error = toUploadServiceError(axiosError(429, { "retry-after": "4.2" }));
    expect(message(error, PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY)).toBe(`${UPLOAD_RATE_LIMITED_KEY}:{"seconds":5}`);
    expect(message(error)).toBe(`${UPLOAD_RATE_LIMITED_KEY}:{"seconds":5}`);
  });

  it("switches to whole hours, rounded up, above an hour", () => {
    const wait = (value: string) => message(toUploadServiceError(axiosError(429, { "retry-after": value })));
    expect(wait(String(MAX_WAIT_IN_SECONDS))).toBe(`${UPLOAD_RATE_LIMITED_KEY}:{"seconds":3600}`);
    expect(wait("3601")).toBe(`${UPLOAD_RATE_LIMITED_HOURS_KEY}:{"hours":2}`);
    expect(wait("86400")).toBe(`${UPLOAD_RATE_LIMITED_HOURS_KEY}:{"hours":24}`);
    expect(wait("Tue, 01 Dec 2026 12:00:00 GMT")).toBe(`${UPLOAD_RATE_LIMITED_HOURS_KEY}:{"hours":24}`);
  });

  it("leaves every other error as it was", () => {
    expect(message(toUploadServiceError(axiosError(500, {}, { error: "boom" })))).toBe(FALLBACK);
    expect(message(toUploadServiceError(axiosError(400, {}, OVER_BUDGET)), PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY)).toBe(
      FALLBACK
    );
    expect(message(undefined, PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY)).toBe(FALLBACK);
  });
});
