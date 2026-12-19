/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { EventEmitter } from "node:events";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  connected,
  guardUnauthenticatedSocket,
  QUEUED_MAX_BYTES,
  QUEUED_MAX_DOCUMENTS,
  UNAUTHENTICATED_TIMEOUT_MS,
} from "@/lib/unauthenticated-socket-guard";

const socket = () => Object.assign(new EventEmitter(), { close: vi.fn(), terminate: vi.fn() });
const guard = (ws: ReturnType<typeof socket>) =>
  guardUnauthenticatedSocket(ws as never, { maxBytes: 100, maxDocuments: 2, timeoutMs: 1000 });

// A lib0 var-uint, as Hocuspocus length-prefixes the page name.
const varUint = (value: number) => {
  const bytes: number[] = [];
  while (value >= 0x80) {
    bytes.push((value & 0x7f) | 0x80);
    value = Math.floor(value / 128);
  }
  bytes.push(value);
  return Buffer.from(bytes);
};
// A Hocuspocus message: the page name as a var-string, then the rest of the frame.
const frame = (name: string, size: number) => {
  const encoded = Buffer.from(name);
  return Buffer.concat([varUint(encoded.length), encoded, Buffer.alloc(size)]);
};

const expectRejected = (ws: ReturnType<typeof socket>, reason = "Authentication required") => {
  expect(ws.close).toHaveBeenCalledExactlyOnceWith(1008, reason);
  expect(ws.terminate).toHaveBeenCalledOnce();
};

describe("guardUnauthenticatedSocket", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("defaults to 10 seconds, 1 MiB and 8 pages", () => {
    expect(UNAUTHENTICATED_TIMEOUT_MS).toBe(10_000);
    expect(QUEUED_MAX_BYTES).toBe(1024 * 1024);
    expect(QUEUED_MAX_DOCUMENTS).toBe(8);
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
    [
      "frames without a readable page name",
      () => Buffer.from([0xff, 0xff, 0xff, 0xff, 0xff, 0x01, ...Buffer.alloc(95)]),
    ],
  ])("counts %s toward the budget", (_kind, sent) => {
    const ws = socket();
    guard(ws);
    ws.emit("message", sent());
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

  it("lifts the deadline once a page is authorized", () => {
    const ws = socket();
    guard(ws).markAuthenticated();
    expect(vi.getTimerCount()).toBe(0);
    vi.advanceTimersByTime(5000);
    expect(ws.close).not.toHaveBeenCalled();
  });

  it("stops counting an open page's messages and releases what it queued", () => {
    const ws = socket();
    const { markAuthenticated, documentOpened } = guard(ws);
    ws.emit("message", frame("a", 90));
    markAuthenticated();
    documentOpened("a");
    ws.emit("message", frame("a", 1000));
    ws.emit("message", frame("b", 90));
    expect(ws.close).not.toHaveBeenCalled();
  });

  it("does not count a queued frame twice when Hocuspocus hands it to the opened page", () => {
    const ws = socket();
    const { documentOpened } = guard(ws);
    const queued = frame("a", 60);
    ws.emit("message", queued);
    ws.emit("message", queued);
    ws.emit("message", frame("b", 30));
    expect(ws.close).not.toHaveBeenCalled();
    documentOpened("a");
    ws.emit("message", frame("b", 60));
    expect(ws.close).not.toHaveBeenCalled();
  });

  it("keeps counting pages that are not open after another page opened", () => {
    const ws = socket();
    guard(ws).documentOpened("a");
    ws.emit("message", frame("b", 60));
    ws.emit("message", frame("b", 60));
    expectRejected(ws, "Too many unopened documents");
  });

  it("closes a socket that names more pages than allowed without opening them", () => {
    const ws = socket();
    guard(ws).documentOpened("a");
    ws.emit("message", frame("b", 1));
    ws.emit("message", frame("c", 1));
    expect(ws.close).not.toHaveBeenCalled();
    ws.emit("message", frame("d", 1));
    expectRejected(ws, "Too many unopened documents");
  });

  it("counts a page again once its connection closes", () => {
    const ws = socket();
    const { documentOpened, documentClosed } = guard(ws);
    documentOpened("a");
    ws.emit("message", frame("a", 1000));
    documentClosed("a");
    ws.emit("message", frame("a", 200));
    expectRejected(ws, "Too many unopened documents");
  });

  it.each([
    ["a truncated frame", () => Buffer.concat([Buffer.from([200]), Buffer.from("a"), Buffer.alloc(99)])],
    ["a non-UTF-8 page name", () => Buffer.concat([Buffer.from([1, 0xff]), Buffer.alloc(99)])],
    [
      "an overlong length prefix",
      () => Buffer.concat([Buffer.from([0x81, 0x80, 0x80, 0x80, 0x80, 0x00]), Buffer.from("a"), Buffer.alloc(94)]),
    ],
  ])("counts %s toward the budget and never matches an open page", (_kind, malformed) => {
    const ws = socket();
    const { documentOpened } = guard(ws);
    documentOpened("a");
    documentOpened("\uFFFD");
    ws.emit("message", malformed());
    expectRejected(ws, "Too many unopened documents");
  });

  it("reads a multi-byte length prefix", () => {
    const ws = socket();
    const { documentOpened } = guard(ws);
    const long = "p".repeat(200);
    expect(frame(long, 0).subarray(0, 2)).toEqual(Buffer.from([0xc8, 0x01]));
    documentOpened(long);
    ws.emit("message", frame(long, 1000));
    expect(ws.close).not.toHaveBeenCalled();
    ws.emit("message", frame("q".repeat(200), 0));
    expectRejected(ws, "Too many unopened documents");
  });

  it("releases a page's queued bytes when it reopens", () => {
    const ws = socket();
    const { documentOpened, documentClosed } = guard(ws);
    documentOpened("a");
    documentClosed("a");
    ws.emit("message", frame("a", 60));
    documentOpened("a");
    ws.emit("message", frame("b", 60));
    expect(ws.close).not.toHaveBeenCalled();
  });

  it("leaves two open pages alone and counts the one that closes", () => {
    const ws = socket();
    const { documentOpened, documentClosed } = guard(ws);
    documentOpened("a");
    documentOpened("b");
    ws.emit("message", frame("a", 1000));
    ws.emit("message", frame("b", 1000));
    expect(ws.close).not.toHaveBeenCalled();
    documentClosed("a");
    ws.emit("message", frame("b", 1000));
    expect(ws.close).not.toHaveBeenCalled();
    ws.emit("message", frame("a", 100));
    expectRejected(ws, "Too many unopened documents");
  });

  it("clears its timer and listeners when the socket closes first", () => {
    const ws = socket();
    guard(ws);
    ws.emit("close");
    expect(vi.getTimerCount()).toBe(0);
    expect(ws.listenerCount("message")).toBe(0);
    vi.advanceTimersByTime(5000);
    expect(ws.close).not.toHaveBeenCalled();
  });
});

describe("connected hook", () => {
  it("opens the page on the socket's guard and closes it with the connection", async () => {
    const documentOpened = vi.fn();
    const documentClosed = vi.fn();
    const connection = { onClose: vi.fn<(callback: () => void) => void>() };
    await connected({ context: { documentOpened, documentClosed }, documentName: "a", connection } as never);
    expect(documentOpened).toHaveBeenCalledExactlyOnceWith("a");
    expect(documentClosed).not.toHaveBeenCalled();
    connection.onClose.mock.calls[0][0]();
    expect(documentClosed).toHaveBeenCalledExactlyOnceWith("a");
  });

  it("ignores a connection without a guard", async () => {
    await expect(connected({ context: {}, documentName: "a", connection: {} } as never)).resolves.toBeUndefined();
  });
});
