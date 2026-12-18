/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { EventEmitter } from "node:events";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  guardUnauthenticatedSocket,
  UNAUTHENTICATED_MAX_BYTES,
  UNAUTHENTICATED_TIMEOUT_MS,
} from "@/lib/unauthenticated-socket-guard";

const socket = () => Object.assign(new EventEmitter(), { close: vi.fn(), terminate: vi.fn() });
const guard = (ws: ReturnType<typeof socket>) =>
  guardUnauthenticatedSocket(ws as never, { maxBytes: 100, timeoutMs: 1000 });

const expectRejected = (ws: ReturnType<typeof socket>) => {
  expect(ws.close).toHaveBeenCalledExactlyOnceWith(1008, "Authentication required");
  expect(ws.terminate).toHaveBeenCalledOnce();
};

describe("guardUnauthenticatedSocket", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("defaults to 10 seconds and 1 MiB", () => {
    expect(UNAUTHENTICATED_TIMEOUT_MS).toBe(10_000);
    expect(UNAUTHENTICATED_MAX_BYTES).toBe(1024 * 1024);
  });

  it("closes with 1008 and drops a socket that is not authenticated in time", () => {
    const ws = socket();
    guard(ws);
    vi.advanceTimersByTime(999);
    expect(ws.close).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expectRejected(ws);
  });

  it("closes with 1008 and drops a socket that sends more than the budget before authenticating", () => {
    const ws = socket();
    guard(ws);
    ws.emit("message", Buffer.alloc(60));
    ws.emit("message", Buffer.alloc(40));
    expect(ws.close).not.toHaveBeenCalled();
    ws.emit("message", Buffer.alloc(1));
    expectRejected(ws);
  });

  it.each([
    ["text frames", () => "é".repeat(51)],
    ["fragmented frames", () => [Buffer.alloc(50), Buffer.alloc(51)]],
    ["array buffers", () => new ArrayBuffer(101)],
  ])("counts %s toward the budget", (_kind, frame) => {
    const ws = socket();
    guard(ws);
    ws.emit("message", frame());
    expectRejected(ws);
  });

  it("clears its timer and listeners once rejected, so it trips only once", () => {
    const ws = socket();
    guard(ws);
    ws.emit("message", Buffer.alloc(200));
    expect(ws.listenerCount("message")).toBe(0);
    expect(ws.listenerCount("close")).toBe(0);
    expect(vi.getTimerCount()).toBe(0);
    vi.advanceTimersByTime(5000);
    expectRejected(ws);
  });

  it("leaves an authenticated socket alone and clears its timer and listeners", () => {
    const ws = socket();
    guard(ws)();
    expect(vi.getTimerCount()).toBe(0);
    expect(ws.listenerCount("message")).toBe(0);
    expect(ws.listenerCount("close")).toBe(0);
    ws.emit("message", Buffer.alloc(1000));
    vi.advanceTimersByTime(5000);
    expect(ws.close).not.toHaveBeenCalled();
    expect(ws.terminate).not.toHaveBeenCalled();
  });

  it("counts only what was sent before authentication", () => {
    const ws = socket();
    const markAuthenticated = guard(ws);
    ws.emit("message", Buffer.alloc(90));
    markAuthenticated();
    markAuthenticated();
    ws.emit("message", Buffer.alloc(90));
    expect(ws.close).not.toHaveBeenCalled();
  });

  it("clears its timer when the socket closes first", () => {
    const ws = socket();
    guard(ws);
    ws.emit("close");
    expect(vi.getTimerCount()).toBe(0);
    expect(ws.listenerCount("message")).toBe(0);
    vi.advanceTimersByTime(5000);
    expect(ws.close).not.toHaveBeenCalled();
  });
});
