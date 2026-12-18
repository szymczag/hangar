/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import { createShutdownHandler } from "@/lib/shutdown";

function deferred() {
  let resolve!: () => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("shutdown signal handler", () => {
  afterEach(() => vi.useRealTimers());

  it("exits 0 only after the server has stopped and stored its documents", async () => {
    const stopped = deferred();
    const exit = vi.fn();
    const shutdown = createShutdownHandler({ destroy: () => stopped.promise, exit, timeoutMs: 1_000 });
    const handling = shutdown("SIGTERM");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(exit).not.toHaveBeenCalled();
    stopped.resolve();
    await handling;
    expect(exit).toHaveBeenCalledExactlyOnceWith(0);
  });

  it("exits 1 when stopping fails", async () => {
    const exit = vi.fn();
    const shutdown = createShutdownHandler({
      destroy: () => Promise.reject(new Error("Failed to persist 1 document(s) during shutdown: wiki")),
      exit,
      timeoutMs: 1_000,
    });
    await shutdown("SIGINT");
    expect(exit).toHaveBeenCalledExactlyOnceWith(1);
  });

  it("exits 1 when stopping does not finish in time", async () => {
    vi.useFakeTimers();
    const exit = vi.fn();
    const shutdown = createShutdownHandler({ destroy: () => new Promise(() => {}), exit, timeoutMs: 8_000 });
    void shutdown("SIGTERM");
    await vi.advanceTimersByTimeAsync(7_999);
    expect(exit).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(exit).toHaveBeenCalledExactlyOnceWith(1);
  });

  it("exits 1 at once on a second signal and stops the server only once", async () => {
    const destroy = vi.fn(() => new Promise<void>(() => {}));
    const exit = vi.fn();
    const shutdown = createShutdownHandler({ destroy, exit, timeoutMs: 60_000 });
    void shutdown("SIGTERM");
    await shutdown("SIGINT");
    expect(exit).toHaveBeenCalledExactlyOnceWith(1);
    expect(destroy).toHaveBeenCalledOnce();
  });
});
