/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * A 429 from an endpoint that spends the per-user upload budget.
 *
 * The services reject with the response body, which drops the status and the
 * headers. A refused upload needs both: the API answers a request that could
 * never fit the budget (a page duplicate with more images than the whole
 * budget) with a 429 whose body carries `UPLOAD_EXCEEDS_BUDGET`, and a
 * request that only has to wait with a 429 and `Retry-After`. The body is
 * kept as `data`.
 */
export class UploadRateLimitError extends Error {
  readonly status = 429;

  constructor(
    /** The raw `Retry-After` value, or `undefined` when the response had none. */
    readonly retryAfter: string | undefined,
    readonly data: unknown
  ) {
    super("Upload rate limit reached");
    this.name = "UploadRateLimitError";
  }
}

type TAxiosLikeResponse = { status?: number; data?: unknown; headers?: unknown };

export const readHeader = (headers: unknown, name: string): string | undefined => {
  if (!headers || typeof headers !== "object") return undefined;
  // AxiosHeaders matches names case-insensitively; a plain object may not.
  const getter = (headers as { get?: unknown }).get;
  if (typeof getter === "function") {
    const value: unknown = (getter as (header: string) => unknown).call(headers, name);
    return value === undefined || value === null || value === false ? undefined : String(value);
  }
  const entry = Object.entries(headers).find(([key]) => key.toLowerCase() === name.toLowerCase());
  return entry === undefined || entry[1] === undefined || entry[1] === null ? undefined : String(entry[1]);
};

/**
 * The value a service rethrows for a failed request: the response body as
 * before, except a 429, which becomes an `UploadRateLimitError`.
 */
export const toUploadServiceError = (error: unknown): unknown => {
  const response = (error as { response?: TAxiosLikeResponse } | undefined)?.response;
  if (response?.status !== 429) return response?.data;
  return new UploadRateLimitError(readHeader(response.headers, "retry-after"), response.data);
};

/**
 * Whole seconds to wait from a `Retry-After` value (delay-seconds or an
 * HTTP date), rounded up and at least 1, or `undefined` when it is unusable.
 */
export const parseRetryAfterSeconds = (value: string, now: number = Date.now()): number | undefined => {
  const trimmed = value.trim();
  if (!trimmed) return undefined;
  if (/^\d+(\.\d+)?$/.test(trimmed)) {
    const seconds = Math.ceil(Number(trimmed));
    return Number.isFinite(seconds) ? Math.max(seconds, 1) : undefined;
  }
  // An HTTP date names its day and month; Date.parse would also take "-5" as a year.
  if (!/^[A-Za-z]{3}, /.test(trimmed)) return undefined;
  const date = Date.parse(trimmed);
  if (Number.isNaN(date)) return undefined;
  return Math.max(Math.ceil((date - now) / 1000), 1);
};

/** The API's code for a request that stores more files than the whole budget. */
export const UPLOAD_EXCEEDS_BUDGET_ERROR_CODE = 5901;

const exceedsBudget = (data: unknown): boolean => {
  if (!data || typeof data !== "object") return false;
  const { error_code: code, error_message: message } = data as { error_code?: unknown; error_message?: unknown };
  return Number(code) === UPLOAD_EXCEEDS_BUDGET_ERROR_CODE || message === "UPLOAD_EXCEEDS_BUDGET";
};

export type TUploadRateLimit =
  | { kind: "over_budget" }
  | { kind: "retry_after"; seconds: number }
  | { kind: "rate_limited" };

/**
 * What a rejection says about the upload budget, or `undefined` for any other
 * error, which keeps its existing message.
 *
 * Only the API's explicit `UPLOAD_EXCEEDS_BUDGET` code means a request can
 * never fit. A missing `Retry-After` alone does not: a proxy's 429, a
 * stripped header or a wait DRF could not compute look the same. Such a 429,
 * or one whose header cannot be read, is `rate_limited` with no wait.
 */
export const getUploadRateLimit = (error: unknown, now: number = Date.now()): TUploadRateLimit | undefined => {
  if (!(error instanceof UploadRateLimitError)) return undefined;
  if (exceedsBudget(error.data)) return { kind: "over_budget" };
  const seconds = error.retryAfter === undefined ? undefined : parseRetryAfterSeconds(error.retryAfter, now);
  return seconds === undefined ? { kind: "rate_limited" } : { kind: "retry_after", seconds };
};

/** "Too many copies or uploads right now. Try again in N seconds." (common.json) */
export const UPLOAD_RATE_LIMITED_KEY = "upload_rate_limited";
/** The same in hours, for a wait above `MAX_WAIT_IN_SECONDS` (common.json). */
export const UPLOAD_RATE_LIMITED_HOURS_KEY = "upload_rate_limited_hours";
/** A 429 with no usable wait: "... Try again shortly." (common.json) */
export const UPLOAD_RATE_LIMITED_LATER_KEY = "upload_rate_limited_later";
/** The page has more images than the whole upload budget (page.json). */
export const PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY = "page_actions.duplicate.too_many_images";
/** Longer waits are shown in whole hours, rounded up. */
export const MAX_WAIT_IN_SECONDS = 3600;

type TUploadRateLimitMessageOptions = {
  t: (key: string, params?: Record<string, unknown>) => string;
  /** The message every other error keeps. */
  fallback: string;
  /** Key for a request larger than the whole budget; without it that case keeps `fallback`. */
  overBudgetKey?: string;
  now?: number;
};

/** The toast message for a failed upload-budget request. */
export const getUploadRateLimitMessage = (error: unknown, options: TUploadRateLimitMessageOptions): string => {
  const { t, fallback, overBudgetKey, now } = options;
  const limit = getUploadRateLimit(error, now);
  if (!limit) return fallback;
  switch (limit.kind) {
    case "retry_after":
      return limit.seconds > MAX_WAIT_IN_SECONDS
        ? t(UPLOAD_RATE_LIMITED_HOURS_KEY, { hours: Math.ceil(limit.seconds / 3600) })
        : t(UPLOAD_RATE_LIMITED_KEY, { seconds: limit.seconds });
    case "rate_limited":
      return t(UPLOAD_RATE_LIMITED_LATER_KEY);
    case "over_budget":
      return overBudgetKey ? t(overBudgetKey) : fallback;
  }
};
