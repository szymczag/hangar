/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { EventEmitter } from "node:events";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Mock } from "vitest";
import type { Doc } from "yjs";
import { useYjsSetup } from "../use-yjs-setup";

interface TestProvider extends EventEmitter {
  document: Doc;
  options: { onAuthenticationFailed?: () => void };
  configuration: {
    websocketProvider: {
      shouldConnect: boolean;
      disconnect: Mock;
      connect: Mock;
    };
  };
  destroy: Mock;
  options: { onSynced: () => void };
}

const testState = vi.hoisted(() => ({ providers: [] as TestProvider[] }));

vi.mock("@hocuspocus/provider", async () => {
  const { EventEmitter } = await import("node:events");
  const { Doc } = await import("yjs");
  return {
    HocuspocusProvider: class extends EventEmitter {
      document = new Doc();
      configuration = {
        websocketProvider: { shouldConnect: true, disconnect: vi.fn(), connect: vi.fn() },
      };
      destroy = vi.fn(() => {
        this.document.destroy();
        this.removeAllListeners();
      });

      constructor(public options: { onSynced: () => void; onAuthenticationFailed?: () => void }) {
        super();
        testState.providers.push(this);
      }
    },
  };
});

vi.mock("y-indexeddb", () => ({
  IndexeddbPersistence: class {
    on = vi.fn();
    off = vi.fn();
    destroy = vi.fn();
  },
}));

let root: Root;
let container: HTMLDivElement;
let session: ReturnType<typeof useYjsSetup>;

function Harness({ docId }: { docId: string }) {
  session = useYjsSetup({ docId, serverUrl: "ws://localhost/live", authToken: "test-token" });
  return null;
}

beforeEach(async () => {
  Reflect.set(globalThis, "IS_REACT_ACT_ENVIRONMENT", true);
  testState.providers.length = 0;
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  await act(() => root.render(createElement(Harness, { docId: "wiki" })));
});

afterEach(async () => {
  await act(() => root.unmount());
  container.remove();
  Reflect.deleteProperty(globalThis, "IS_REACT_ACT_ENVIRONMENT");
});

// Emits one transient close at each offset (ms) from `start`, as failed reconnects would.
async function loseConnection(provider: TestProvider, offsets: number[], start = Date.now()) {
  const now = vi.spyOn(Date, "now");
  try {
    await act(() => {
      for (const offset of offsets) {
        now.mockReturnValue(start + offset);
        provider.emit("close", { event: { code: 1006 } });
      }
    });
  } finally {
    now.mockRestore();
  }
}

describe("reconnecting after a lost connection", () => {
  it("keeps reconnecting through a server restart instead of giving up after three attempts", async () => {
    const provider = testState.providers[0];
    // The server's restart close, then failed attempts as the provider backs off, over about 25 s.
    await loseConnection(provider, [0, 1_000, 3_000, 7_000, 15_000, 25_000]);

    expect(session?.state.stage).toMatchObject({ kind: "reconnecting", attempt: 6 });
    expect(provider.configuration.websocketProvider.shouldConnect).toBe(true);
    expect(provider.configuration.websocketProvider.disconnect).not.toHaveBeenCalled();
  });

  it("gives up once the loss has lasted a minute", async () => {
    const provider = testState.providers[0];
    const start = Date.now();
    await loseConnection(provider, [0, 1_000, 3_000, 59_999], start);
    expect(session?.state.stage).toMatchObject({ kind: "reconnecting", attempt: 4 });

    await loseConnection(provider, [60_000], start);
    expect(session?.state.stage).toMatchObject({ kind: "disconnected", error: { type: "max-retries" } });
    expect(provider.configuration.websocketProvider.shouldConnect).toBe(false);
  });

  it("measures a new loss afresh after the connection came back", async () => {
    const provider = testState.providers[0];
    const start = Date.now();
    await loseConnection(provider, [0, 1_000, 3_000, 50_000], start);
    await act(() => provider.options.onSynced());
    await loseConnection(provider, [60_000, 61_000, 63_000], start);
    expect(session?.state.stage).toMatchObject({ kind: "reconnecting", attempt: 3 });
  });
});

describe("collaboration forced disconnection", () => {
  it.each([
    ["document_too_large", true],
    ["document_too_deep", true],
    ["admin_request", false],
    ["memory_pressure", false],
    ["server_shutdown", false],
  ])(
    "stops reconnecting after a %s message followed by a v3 close event (permanent: %s)",
    async (reason, permanent) => {
      const provider = testState.providers[0];
      await act(() => {
        provider.emit("stateless", { payload: JSON.stringify({ type: "force_close", reason, code: 4001 }) });
        provider.emit("close", { event: { code: 1000, reason } });
      });

      expect(session?.state.stage).toMatchObject({
        kind: "disconnected",
        error: { type: "forced-close", reason, permanent },
      });
      expect(session?.state.isServerDisconnected).toBe(true);
      expect(provider.configuration.websocketProvider.shouldConnect).toBe(false);
      expect(provider.configuration.websocketProvider.disconnect).toHaveBeenCalledOnce();
    }
  );

  it.each(["lock", "null", '"force_close"', "[]", '{"action":"error"}', '{"type":"property_updated"}'])(
    "keeps transient-close retries after an unrelated or non-JSON stateless payload: %s",
    async (payload) => {
      const provider = testState.providers[0];
      await act(() => {
        provider.emit("stateless", { payload });
        provider.emit("close", { event: { code: 1006 } });
      });

      expect(session?.state.stage).toEqual({ kind: "reconnecting", attempt: 1 });
      expect(provider.configuration.websocketProvider.shouldConnect).toBe(true);
      expect(provider.configuration.websocketProvider.disconnect).not.toHaveBeenCalled();
    }
  );

  it("removes the listener and clears a pending forced-close signal when switching documents", async () => {
    const previousProvider = testState.providers[0];
    const off = vi.spyOn(previousProvider, "off");
    await act(() => {
      previousProvider.emit("stateless", { payload: '{"type":"force_close"}' });
      root.render(createElement(Harness, { docId: "another-wiki" }));
    });

    expect(off).toHaveBeenCalledWith("stateless", expect.any(Function));
    expect(previousProvider.destroy).toHaveBeenCalledOnce();

    const provider = testState.providers[1];
    await act(() => {
      provider.emit("close", { event: { code: 1006 } });
    });
    expect(session?.state.stage).toEqual({ kind: "reconnecting", attempt: 1 });
    expect(provider.configuration.websocketProvider.shouldConnect).toBe(true);
  });

  it.each([
    ["focus", () => window.dispatchEvent(new Event("focus"))],
    ["visibility", () => document.dispatchEvent(new Event("visibilitychange"))],
    ["online", () => window.dispatchEvent(new Event("online"))],
  ])("does not reconnect on %s after the server closed the document", async (_label, trigger) => {
    const provider = testState.providers[0];
    await act(() => {
      provider.emit("stateless", {
        payload: JSON.stringify({ type: "force_close", reason: "document_too_deep", code: 4000 }),
      });
      provider.emit("close", { event: { code: 1000 } });
    });
    const ws = provider.configuration.websocketProvider;
    ws.connect.mockClear();

    await act(() => trigger());

    expect(ws.connect).not.toHaveBeenCalled();
    expect(ws.shouldConnect).toBe(false);
    expect(session?.state.stage).toMatchObject({ kind: "disconnected", error: { reason: "document_too_deep" } });
  });

  it("still reconnects on focus after retries ran out on a transient loss", async () => {
    const provider = testState.providers[0];
    await loseConnection(provider, [0, 30_000, 60_000]);
    expect(session?.state.stage).toMatchObject({ kind: "disconnected", error: { type: "max-retries" } });

    await act(() => window.dispatchEvent(new Event("focus")));

    expect(provider.configuration.websocketProvider.connect).toHaveBeenCalledOnce();
  });

  it.each(["admin_request", "server_shutdown"])(
    "reconnects on focus after a %s close, which does not refuse the document",
    async (reason) => {
      const provider = testState.providers[0];
      await act(() => {
        provider.emit("stateless", { payload: JSON.stringify({ type: "force_close", reason, code: 4000 }) });
        provider.emit("close", { event: { code: 1000 } });
      });

      await act(() => window.dispatchEvent(new Event("focus")));

      expect(provider.configuration.websocketProvider.connect).toHaveBeenCalledOnce();
    }
  );

  it.each(["document_too_large", "document_too_deep"])(
    "keeps the %s close when pausing the provider closes its socket again",
    async (reason) => {
      const provider = testState.providers[0];
      await act(() => {
        provider.emit("stateless", { payload: JSON.stringify({ type: "force_close", reason, code: 4000 }) });
        provider.emit("close", { event: { code: 1000 } });
      });
      const closedStage = session?.state.stage;

      // Pausing closes the socket, which reports one more close.
      await act(() => {
        provider.emit("close", { event: { code: 1005 } });
      });

      expect(session?.state.stage).toBe(closedStage);
      expect(session?.state.stage).toMatchObject({
        kind: "disconnected",
        error: { type: "forced-close", reason, permanent: true },
      });
    }
  );

  it("keeps the retries-exhausted stage when pausing closes the socket again", async () => {
    const provider = testState.providers[0];
    await loseConnection(provider, [0, 30_000, 60_000]);
    const closedStage = session?.state.stage;

    await act(() => {
      provider.emit("close", { event: { code: 1005 } });
    });

    expect(session?.state.stage).toBe(closedStage);
  });

  it("handles closes again once focus reconnects a paused provider", async () => {
    const provider = testState.providers[0];
    await act(() => {
      provider.emit("stateless", { payload: JSON.stringify({ type: "force_close", reason: "admin_request" }) });
      provider.emit("close", { event: { code: 1000 } });
    });
    await act(() => window.dispatchEvent(new Event("focus")));
    expect(provider.configuration.websocketProvider.connect).toHaveBeenCalledOnce();

    await act(() => {
      provider.emit("close", { event: { code: 1006 } });
    });

    expect(session?.state.stage).toMatchObject({ kind: "reconnecting", attempt: 1 });
  });

  it("treats a forced close code without a reason as not permanent", async () => {
    const provider = testState.providers[0];
    await act(() => {
      provider.emit("close", { event: { code: 4001 } });
    });
    expect(session?.state.stage).toMatchObject({ kind: "disconnected", error: { permanent: false } });
  });

  it("keeps a refused authentication when the server then closes the socket with 1008", async () => {
    const provider = testState.providers[0];
    await act(() => provider.options.onAuthenticationFailed?.());
    const refusedStage = session?.state.stage;
    expect(refusedStage).toMatchObject({ kind: "disconnected", error: { type: "auth-failed" } });

    await act(() => {
      provider.emit("close", { event: { code: 1008, reason: "Authentication required" } });
      // Pausing closes the socket, which reports one more close.
      provider.emit("close", { event: { code: 1005 } });
    });

    expect(session?.state.stage).toBe(refusedStage);
    expect(provider.configuration.websocketProvider.shouldConnect).toBe(false);
    expect(provider.configuration.websocketProvider.disconnect).toHaveBeenCalledOnce();
    expect(provider.configuration.websocketProvider.connect).not.toHaveBeenCalled();

    // Focus still tries again, as it did while the refused socket stayed open.
    await act(() => window.dispatchEvent(new Event("focus")));
    expect(provider.configuration.websocketProvider.connect).toHaveBeenCalledOnce();
  });

  it("retries a 1008 close that follows no refusal, as any other lost connection", async () => {
    const provider = testState.providers[0];
    await act(() => {
      provider.emit("close", { event: { code: 1008, reason: "Authentication required" } });
    });
    expect(session?.state.stage).toEqual({ kind: "reconnecting", attempt: 1 });
    expect(provider.configuration.websocketProvider.shouldConnect).toBe(true);
  });
});
