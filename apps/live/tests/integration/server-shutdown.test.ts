/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { once } from "node:events";
import type { Server as HttpServer } from "node:http";
import type { AddressInfo } from "node:net";
import { HocuspocusProvider } from "@hocuspocus/provider";
import { Hocuspocus } from "@hocuspocus/server";
import type { Express } from "express";
import * as Y from "yjs";
import { describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  hocuspocus: undefined as unknown,
  redisDisconnect: vi.fn(() => Promise.resolve()),
}));

vi.mock("@/env", () => ({
  env: {
    PORT: 0,
    LIVE_BASE_PATH: "/live",
    COMPRESSION_LEVEL: 6,
    COMPRESSION_THRESHOLD: 1024,
    LIVE_SHUTDOWN_TIMEOUT_SECONDS: 7,
    CORS_ALLOWED_ORIGINS: "",
  },
}));
vi.mock("@/controllers", async () => ({
  CONTROLLERS: [(await import("@/controllers/collaboration.controller")).CollaborationController],
}));
vi.mock("@/hocuspocus", () => ({
  HocusPocusServerManager: { getInstance: () => ({ initialize: () => Promise.resolve(state.hocuspocus) }) },
}));
vi.mock("@/redis", () => ({
  redisManager: { initialize: () => Promise.resolve(), disconnect: state.redisDisconnect },
}));

const { Server } = await import("@/server");

describe("Server.destroy with a connected editor", () => {
  it("closes the editor's socket as a restart and stores its last edit, without waiting for a timeout", async () => {
    const stored: string[] = [];
    state.hocuspocus = new Hocuspocus({
      quiet: true,
      // Longer than the test: only the shutdown stores the edit.
      debounce: 60_000,
      onAuthenticate: () => Promise.resolve({}),
      onStoreDocument: ({ document }) => {
        stored.push(document.getText("body").toString());
        return Promise.resolve();
      },
    });
    const server = new Server();
    await server.initialize();
    const httpServer: HttpServer = (server as unknown as { app: Express }).app.listen(0);
    Object.assign(server, { httpServer });
    await once(httpServer, "listening");
    const { port } = httpServer.address() as AddressInfo;

    const document = new Y.Doc();
    const closes: number[] = [];
    const provider = new HocuspocusProvider({
      url: `ws://127.0.0.1:${port}/live/collaboration`,
      name: "wiki",
      document,
      token: "test-token",
      onClose: ({ event }) => closes.push(event.code),
    });
    try {
      await vi.waitFor(() => expect(provider.isSynced).toBe(true), { timeout: 5_000 });
      document.getText("body").insert(0, "last edit before the restart");
      await vi.waitFor(() => expect(provider.hasUnsyncedChanges).toBe(false));

      const started = Date.now();
      await server.destroy();

      expect(Date.now() - started).toBeLessThan(3_000);
      expect(stored).toEqual(["last edit before the restart"]);
      expect(closes).toContain(1012);
      expect(state.redisDisconnect).toHaveBeenCalledOnce();
    } finally {
      provider.configuration.websocketProvider.destroy();
      provider.destroy();
      document.destroy();
      httpServer.closeAllConnections();
    }
  });
});
