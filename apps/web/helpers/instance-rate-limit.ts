/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { parseRetryAfterSeconds, readHeader } from "./upload-rate-limit";

type TRequestError = { response?: { status?: number; headers?: unknown } } | undefined;

const FALLBACK_SECONDS = 10;
const MAX_SECONDS = 60;
const SPREAD_SECONDS = 10;

/** Whether the instance read was refused because of its rate limit. */
export const isRateLimited = (error: unknown): boolean => (error as TRequestError)?.response?.status === 429;

/**
 * Milliseconds until the refused instance read is tried again: `Retry-After`,
 * at most a minute, plus up to ten seconds. The limit is shared by everybody
 * behind one address, and the extra time keeps them from retrying together. A
 * refused request does not extend the limit, so trying early costs nothing.
 */
export const instanceRetryDelay = (error: unknown, random: number = Math.random()): number => {
  const header = readHeader((error as TRequestError)?.response?.headers, "retry-after");
  const wait = (header === undefined ? undefined : parseRetryAfterSeconds(header)) ?? FALLBACK_SECONDS;
  return (Math.min(wait, MAX_SECONDS) + random * SPREAD_SECONDS) * 1000;
};
