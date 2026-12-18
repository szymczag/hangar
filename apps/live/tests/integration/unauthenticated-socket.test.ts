/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { once } from "node:events";
import type { IncomingMessage } from "node:http";
import { HocuspocusProvider } from "@hocuspocus/provider";
import { Hocuspocus } from "@hocuspocus/server";
import type { Request } from "express";
import { WebSocket, WebSocketServer } from "ws";
import * as Y from "yjs";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

// The real collaboration controller, guard, onAuthenticate and Hocuspocus 3 server; only the API boundary is replaced
// and the guard's deadline shortened.
const { currentUser, getPageAccess } = vi.hoisted(() => ({ currentUser: vi.fn(), getPageAccess: vi.fn() }));
vi.mock("@/services/user.service", () => ({
  UserService: class {
    currentUser = currentUser;
    getPageAccess = getPageAccess;
  },
}));
const TIMEOUT_MS = 300;
vi.mock("@/lib/unauthenticated-socket-guard", async (importOriginal) => {
  const guard = await importOriginal<typeof import("@/lib/unauthenticated-socket-guard")>();
  return {
    ...guard,
    guardUnauthenticatedSocket: (ws: Parameters<typeof guard.guardUnauthenticatedSocket>[0]) =>
      guard.guardUnauthenticatedSocket(ws, { timeoutMs: TIMEOUT_MS }),
  };
});

import { CollaborationController } from "@/controllers/collaboration.controller";
import { onAuthenticate } from "@/lib/auth";
import { UNAUTHENTICATED_MAX_BYTES } from "@/lib/unauthenticated-socket-guard";

const PAGE_ID = "33333333-3333-4333-8333-333333333333";

// A Hocuspocus sync message for the page: the document name, the message type, then the payload.
const syncFrame = (size: number) => {
  const name = Buffer.from(PAGE_ID);
  return Buffer.concat([Buffer.from([name.length]), name, Buffer.from([0]), Buffer.alloc(size)]);
};

describe("an unauthenticated collaboration socket", () => {
  let server: Hocuspocus;
  let socket: WebSocketServer;
  let url: string;

  const rawClient = async () => {
    const client = new WebSocket(url);
    await once(client, "open");
    const closed = once(client, "close").then(([code]) => code as number);
    return { client, closed };
  };

  beforeAll(async () => {
    currentUser.mockImplementation((cookie: string) => Promise.resolve({ id: cookie.slice(8), display_name: "U" }));
    getPageAccess.mockImplementation((cookie: string) => {
      if (cookie === "session=outsider") return Promise.reject(Object.assign(new Error("Not found"), { status: 404 }));
      return Promise.resolve({ project_id: "project", read_only: false });
    });
    server = new Hocuspocus({ quiet: true, onAuthenticate });
    const controller = new CollaborationController(server);
    socket = new WebSocketServer({ host: "127.0.0.1", port: 0 });
    socket.on("connection", (ws, request: IncomingMessage) => controller.handleConnection(ws, request as Request));
    await once(socket, "listening");
    const { port } = socket.address() as { port: number };
    url = `ws://127.0.0.1:${port}/?documentType=project_page&workspaceSlug=ws`;
  });

  afterAll(async () => {
    for (const client of socket.clients) client.terminate();
    await new Promise<void>((resolve) => socket.close(() => resolve()));
  });

  it("is closed with 1008 when it does not authenticate in time", async () => {
    const { client, closed } = await rawClient();
    client.send(syncFrame(16));
    expect(await closed).toBe(1008);
  });

  it("is closed with 1008 once it sends more than the budget, text frames included", async () => {
    const { client, closed } = await rawClient();
    client.send("x".repeat(UNAUTHENTICATED_MAX_BYTES / 2));
    client.send(syncFrame(UNAUTHENTICATED_MAX_BYTES / 2));
    const started = Date.now();
    expect(await closed).toBe(1008);
    expect(Date.now() - started).toBeLessThan(TIMEOUT_MS);
  });

  it("is closed with 1008 after a refused page, as if it never authenticated", async () => {
    const refused = vi.fn();
    const provider = new HocuspocusProvider({
      url,
      name: PAGE_ID,
      token: JSON.stringify({ id: "outsider", cookie: "session=outsider" }),
      onAuthenticationFailed: refused,
    });
    const closed = new Promise<number | undefined>((resolve) =>
      provider.on("close", ({ event }: { event: { code?: number } }) => resolve(event.code))
    );
    expect(await closed).toBe(1008);
    expect(refused).toHaveBeenCalledOnce();
    provider.destroy();
  });

  it("is released once its page is authorized and stays open past the deadline", async () => {
    const document = new Y.Doc();
    const provider = new HocuspocusProvider({
      url,
      name: PAGE_ID,
      document,
      token: JSON.stringify({ id: "editor", cookie: "session=editor" }),
    });
    const closed = vi.fn();
    provider.on("close", closed);
    await new Promise<void>((resolve) => provider.on("synced", () => resolve()));
    await new Promise((resolve) => setTimeout(resolve, TIMEOUT_MS * 2));
    // More than the pre-authentication budget, after authentication.
    document.getText("body").insert(0, "x".repeat(UNAUTHENTICATED_MAX_BYTES + 1));
    await vi.waitFor(() =>
      expect(server.documents.get(PAGE_ID)?.getText("body").length).toBe(UNAUTHENTICATED_MAX_BYTES + 1)
    );
    expect(closed).not.toHaveBeenCalled();
    provider.destroy();
    document.destroy();
  });
});
