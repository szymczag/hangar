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
 * budget) with a 429 and no `Retry-After`, and a request that only has to
 * wait with a 429 and `Retry-After`. The body is kept as `data`.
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

const readHeader = (headers: unknown, name: string): string | undefined => {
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

export type TUploadRateLimit = { kind: "over_budget" } | { kind: "retry_after"; seconds: number };

/**
 * What a rejection says about the upload budget, or `undefined` for any other
 * error (including a 429 whose `Retry-After` cannot be read), which keeps its
 * existing message.
 */
export const getUploadRateLimit = (error: unknown, now: number = Date.now()): TUploadRateLimit | undefined => {
  if (!(error instanceof UploadRateLimitError)) return undefined;
  if (error.retryAfter === undefined) return { kind: "over_budget" };
  const seconds = parseRetryAfterSeconds(error.retryAfter, now);
  return seconds === undefined ? undefined : { kind: "retry_after", seconds };
};

/** "Too many copies or uploads right now. Try again in N seconds." (common.json) */
export const UPLOAD_RATE_LIMITED_KEY = "upload_rate_limited";
/** The page has more images than the whole upload budget (page.json). */
export const PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY = "page_actions.duplicate.too_many_images";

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
  if (limit?.kind === "retry_after") return t(UPLOAD_RATE_LIMITED_KEY, { seconds: limit.seconds });
  if (limit?.kind === "over_budget" && overBudgetKey) return t(overBudgetKey);
  return fallback;
};
