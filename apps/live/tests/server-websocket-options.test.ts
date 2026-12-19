/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { WebSocketServer } from "ws";
import { describe, expect, it, vi } from "vitest";

const servers = vi.hoisted(() => [] as WebSocketServer[]);

vi.mock("express-ws", async (importOriginal) => {
  const { default: expressWs } = await importOriginal<{ default: typeof import("express-ws") }>();
  return {
    default: (...args: Parameters<typeof expressWs>) => {
      const instance = expressWs(...args);
      servers.push(instance.getWss());
      return instance;
    },
  };
});
vi.mock("@/env", () => ({
  env: {
    PORT: 0,
    LIVE_BASE_PATH: "/live",
    COMPRESSION_LEVEL: 6,
    COMPRESSION_THRESHOLD: 1024,
    CORS_ALLOWED_ORIGINS: "",
  },
}));
vi.mock("@/controllers", () => ({ CONTROLLERS: [] }));
vi.mock("@/hocuspocus", () => ({ HocusPocusServerManager: { getInstance: vi.fn() } }));
vi.mock("@/redis", () => ({ redisManager: { disconnect: vi.fn() } }));

const { Server } = await import("@/server");

describe("the live server's websocket options", () => {
  it("caps every frame at 10 MiB instead of the ws default of 100 MiB", () => {
    expect(new Server()).toBeInstanceOf(Server);
    expect(servers).toHaveLength(1);
    expect((servers[0] as unknown as { options: { maxPayload: number } }).options.maxPayload).toBe(10 * 1024 * 1024);
  });
});
