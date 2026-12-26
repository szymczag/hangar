/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { instanceRetryDelay, isRateLimited } from "./instance-rate-limit";

const refused = (retryAfter?: string) => ({
  response: { status: 429, headers: retryAfter === undefined ? {} : { "retry-after": retryAfter } },
});

describe("isRateLimited", () => {
  it("is true for a 429 only", () => {
    expect(isRateLimited(refused())).toBe(true);
    expect(isRateLimited({ response: { status: 503 } })).toBe(false);
    expect(isRateLimited(new Error("Network Error"))).toBe(false);
    expect(isRateLimited(undefined)).toBe(false);
  });
});

describe("instanceRetryDelay", () => {
  it.each([
    ["the wait it is told", "20", 20_000],
    ["at least a second", "0", 1_000],
    ["at most a minute", "3600", 60_000],
    ["ten seconds without a header", undefined, 10_000],
    ["ten seconds for an unreadable header", "soon", 10_000],
  ])("waits %s", (_, header, expected) => {
    expect(instanceRetryDelay(refused(header), 0)).toBe(expected);
  });

  it("adds up to ten seconds, so that tabs behind one address do not retry together", () => {
    expect(instanceRetryDelay(refused("20"), 0.5)).toBe(25_000);
    expect(instanceRetryDelay(refused("3600"), 1)).toBe(70_000);
  });
});
