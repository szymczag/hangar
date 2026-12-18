// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The fallback save sends the page over HTTP while the live connection is
 * down. It must not run once the server has closed the document, must not
 * resend a document the API refused as such, and must back off and stop on
 * failures that might pass later. It used to re-run on every render while
 * disconnected, and every refused save re-rendered it.
 */

import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CollaborationState } from "@plane/editor";
import * as fallback from "./use-page-fallback";
import { usePageFallback } from "./use-page-fallback";

const pageLocales = Object.fromEntries(
  Object.entries(
    import.meta.glob<Record<string, unknown>>("../../../packages/i18n/src/locales/*/page.json", {
      eager: true,
      import: "default",
    })
  ).map(([path, value]) => [path.split("/").at(-2) ?? path, value])
);

vi.mock("@plane/editor/lib", () => ({
  convertBinaryDataToBase64String: () => "AA==",
  getBinaryDataFromDocumentEditorHTMLString: () => new Uint8Array([0]),
}));

const disconnected = (error: Record<string, unknown>) =>
  ({ stage: { kind: "disconnected", error }, isServerSynced: false, isServerDisconnected: true }) as CollaborationState;

const LOST = disconnected({ type: "max-retries", message: "Failed to connect after 3 attempts" });
// As useYjsSetup reports it: only a refused document is permanent.
const closedFor = (reason: string) =>
  disconnected({
    type: "forced-close",
    code: 1000,
    message: "Server forced connection close",
    reason,
    permanent: reason === "document_too_large" || reason === "document_too_deep",
  });
const SYNCED = { stage: { kind: "synced" }, isServerSynced: true, isServerDisconnected: false } as CollaborationState;

const apiError = (status: number, data: unknown = {}) =>
  Object.assign(new Error("refused"), { response: { status, data } });

type THookProps = {
  collaborationState: CollaborationState;
  nextPage?: { id?: string; isContentEditable?: boolean; is_locked?: boolean; archived_at?: string | null };
};

// The live connection's stateless messages, as the editor ref exposes them.
const createRealtime = () => {
  const listeners = new Set<(message: { payload: unknown }) => void>();
  return {
    listeners,
    editorRef: {
      listenToRealTimeUpdate: () => ({
        on: (_event: string, callback: (message: { payload: unknown }) => void) => listeners.add(callback),
        off: (_event: string, callback: (message: { payload: unknown }) => void) => listeners.delete(callback),
      }),
    },
    send: (payload: unknown) => act(() => listeners.forEach((listener) => listener({ payload }))),
  };
};

const setup = (
  state: CollaborationState,
  outcome: () => Promise<void>,
  editable = true,
  extra: Record<string, unknown> = {}
) => {
  const page: Record<string, unknown> & { description_html: string } = {
    id: "page-1",
    name: "Page",
    description_html: "<p>a</p>",
    isContentEditable: editable,
    canCurrentUserEditPage: true,
    is_locked: false,
    archived_at: null,
    ...extra,
  };
  // As the page store does: set the fields in place.
  page.mutateProperties = vi.fn((data: Record<string, unknown>) => Object.assign(page, data));
  // As the page store does: optimistic update, then roll back on failure.
  const updatePageDescription = vi.fn(async (document: { description_html: string }) => {
    const previous = page.description_html;
    page.description_html = document.description_html;
    try {
      await outcome();
    } catch (error) {
      page.description_html = previous;
      throw error;
    }
  });
  let html = 0;
  const editor = {
    setProviderDocument: vi.fn(),
    // Every read returns new HTML, as a document under edit does.
    getDocument: () => ({ binary: new Uint8Array([1]), html: `<p>${++html}</p>`, json: { type: "doc" } }),
  };
  const fetchPageDescription = vi.fn(async () => new ArrayBuffer(0));
  const hook = renderHook(
    ({ collaborationState, nextPage }: THookProps) =>
      usePageFallback({
        editorRef: { current: editor } as never,
        fetchPageDescription,
        collaborationState,
        // New function identities on every render, as the page passes them.
        updatePageDescription: (document) => updatePageDescription(document),
        page: (nextPage ? { ...page, ...nextPage } : page) as never,
      }),
    { initialProps: { collaborationState: state } as THookProps }
  );
  return { hook, page, updatePageDescription, fetchPageDescription };
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

describe("usePageFallback stops on refusals", () => {
  it.each([
    ["400 json_too_deep", apiError(400, { error_code: "json_too_deep" }), "json_too_deep", null],
    ["413", apiError(413), "content_too_large", null],
    ["401", apiError(401), null, "signed_out"],
    ["403", apiError(403), null, "not_saving"],
    ["404", apiError(404), null, "not_saving"],
    ["409", apiError(409), null, "not_saving"],
    ["another 400", apiError(400, { detail: "invalid" }), null, "not_saving"],
  ])("sends once after a %s, shows why, and does not send on its own again", async (_label, error, limit, warning) => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(error));

    await wait(10 * 60_000);
    hook.rerender({ collaborationState: { ...LOST } });
    await wait(60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(1);
    expect(hook.result.current.saveLimit).toBe(limit);
    expect(hook.result.current.saveWarning).toBe(warning);
  });

  it("does not send after the server closed the document", async () => {
    const { hook, updatePageDescription, fetchPageDescription } = setup(closedFor("document_too_deep"), () =>
      Promise.resolve()
    );

    await wait(10 * 60_000);
    hook.rerender({ collaborationState: closedFor("document_too_deep") });
    await wait(60_000);

    expect(fetchPageDescription).not.toHaveBeenCalled();
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it("saves as usual after a close that does not refuse the document", async () => {
    const { updatePageDescription } = setup(closedFor("admin_request"), () => Promise.resolve());
    await wait(0);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });

  it("cancels a pending retry when the server closes the document", async () => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(apiError(502)));
    await wait(0);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);

    hook.rerender({ collaborationState: closedFor("document_too_large") });
    await wait(10 * 60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });

  it("makes one new attempt, and no more, when the connection comes back and drops again", async () => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(apiError(403)));
    await wait(0);

    hook.rerender({ collaborationState: SYNCED });
    await wait(0);
    hook.rerender({ collaborationState: { ...LOST } });
    await wait(5 * 60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(2);
    expect(hook.result.current.saveWarning).toBe("not_saving");
  });
});

describe("usePageFallback backs off on transient failures", () => {
  it.each([
    ["502", apiError(502)],
    ["a network error", new Error("Network Error")],
    ["429", apiError(429)],
  ])("retries %s with growing waits up to the cap and keeps retrying", async (_label, error) => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(error));
    const calls: number[] = [];
    updatePageDescription.mockImplementation(async () => {
      calls.push(Date.now());
      throw error;
    });
    const start = Date.now();

    await wait(15_000);
    // Four failures (at 0, 2, 6 and 14 s): retrying, not yet shown.
    expect(calls).toHaveLength(4);
    expect(hook.result.current.saveWarning).toBeNull();

    await wait(60 * 60_000);

    const gaps = calls.slice(1).map((at, index) => at - calls[index]);
    expect(calls[0] - start).toBe(0);
    expect(gaps.slice(0, 7)).toEqual([2_000, 4_000, 8_000, 16_000, 32_000, 60_000, 60_000]);
    expect(Math.max(...gaps)).toBe(fallback.FALLBACK_RETRY_MAX_MS);
    // At the cap, about once a minute for the hour.
    expect(calls.length).toBeGreaterThan(60);
    expect(calls.length).toBeLessThan(70);
    expect(hook.result.current.saveWarning).toBe("not_saving");
  });

  it("shows the warning after the fifth failure in a row and clears it on success", async () => {
    let fail = true;
    const { hook } = setup(LOST, () => (fail ? Promise.reject(apiError(503)) : Promise.resolve()));

    await wait(14_000);
    expect(hook.result.current.saveWarning).toBeNull();
    await wait(16_000);
    expect(hook.result.current.saveWarning).toBe("not_saving");

    fail = false;
    await wait(32_000);
    expect(hook.result.current.saveWarning).toBeNull();
  });

  it("runs the scheduled retry when the clock moves back", async () => {
    const { updatePageDescription } = setup(LOST, () => Promise.reject(apiError(502)));
    await wait(0);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);

    vi.setSystemTime(Date.now() - 60 * 60_000);
    await wait(2_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(2);
  });

  it("keeps saving on the autosave interval after a success", async () => {
    const { updatePageDescription } = setup(LOST, () => Promise.resolve());

    await wait(0);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);
    await wait(30_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(2);
    await wait(1_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(2);
  });

  it("caps the wait", () => {
    expect(fallback.fallbackRetryDelay(1)).toBe(2_000);
    expect(fallback.fallbackRetryDelay(10)).toBe(fallback.FALLBACK_RETRY_MAX_MS);
  });
});

const pressCtrlS = async () => {
  await act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true }));
  });
  // useAutoSave debounces Ctrl+S by 500 ms.
  await wait(600);
};

describe("usePageFallback on Ctrl+S", () => {
  it.each([
    ["403", apiError(403)],
    ["401", apiError(401)],
    ["413", apiError(413)],
  ])("makes exactly one attempt after a %s stop", async (_label, error) => {
    const { updatePageDescription } = setup(LOST, () => Promise.reject(error));
    await wait(0);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);

    await pressCtrlS();
    await wait(5 * 60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(2);
  });

  it("saves a reduced document once after a limit close, and clears the refusal", async () => {
    let refuse = true;
    const { hook, updatePageDescription } = setup(closedFor("document_too_deep"), () =>
      refuse ? Promise.reject(apiError(400, { error_code: "json_too_deep" })) : Promise.resolve()
    );
    await wait(60_000);
    expect(updatePageDescription).not.toHaveBeenCalled();

    await pressCtrlS();
    await wait(5 * 60_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);
    expect(hook.result.current.saveLimit).toBe("json_too_deep");

    refuse = false;
    await pressCtrlS();
    expect(updatePageDescription).toHaveBeenCalledTimes(2);
    expect(hook.result.current.saveLimit).toBeNull();
    expect(hook.result.current.isSavingAfterClose).toBe(true);
  });

  it("does not schedule retries after a limit close", async () => {
    const { updatePageDescription } = setup(closedFor("document_too_large"), () => Promise.reject(apiError(502)));

    await pressCtrlS();
    await wait(10 * 60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });

  it("does nothing while the live connection is up", async () => {
    const { updatePageDescription } = setup(SYNCED, () => Promise.resolve());

    await pressCtrlS();

    expect(updatePageDescription).not.toHaveBeenCalled();
  });
});

describe("usePageFallback after a limit close and a successful Ctrl+S", () => {
  const resume = async (outcome: { refuse: Error | null }) => {
    const state = closedFor("document_too_deep");
    const ctx = setup(state, () => (outcome.refuse ? Promise.reject(outcome.refuse) : Promise.resolve()));
    await pressCtrlS();
    expect(ctx.updatePageDescription).toHaveBeenCalledTimes(1);
    return { ...ctx, state };
  };

  it("resumes the 30 s autosave without an extra save", async () => {
    const outcome = { refuse: null as Error | null };
    const { hook, updatePageDescription } = await resume(outcome);
    await wait(0);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);
    expect(hook.result.current.resumedAfterClose).toBe(true);

    await wait(30_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(2);
    await wait(30_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(3);
  });

  it.each([
    ["400 json_too_deep", apiError(400, { error_code: "json_too_deep" }), "json_too_deep"],
    ["413", apiError(413), "content_too_large"],
  ])("stops again on a repeat %s with one request", async (_label, error, limit) => {
    const outcome = { refuse: null as Error | null };
    const { hook, updatePageDescription } = await resume(outcome);

    outcome.refuse = error;
    await wait(30_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(2);
    await wait(10 * 60_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(2);
    expect(hook.result.current.saveLimit).toBe(limit);
    expect(hook.result.current.isSavingAfterClose).toBe(false);
  });

  it("switches the limit banner to the saving notice, and back on a repeat refusal", async () => {
    const outcome = { refuse: null as Error | null };
    const { hook } = await resume(outcome);
    const state = closedFor("document_too_deep");

    expect(hook.result.current.isSavingAfterClose).toBe(true);
    expect(
      fallback.getPageLimit(state, hook.result.current.saveLimit, hook.result.current.resumedAfterClose)
    ).toBeNull();

    outcome.refuse = apiError(400, { error_code: "json_too_deep" });
    await wait(30_000);
    expect(hook.result.current.isSavingAfterClose).toBe(false);
    expect(fallback.getPageLimit(state, hook.result.current.saveLimit, hook.result.current.resumedAfterClose)).toBe(
      "json_too_deep"
    );
  });

  it("shows the saving notice after a refused Ctrl+S and a successful one, while the autosave runs", async () => {
    const outcome = { refuse: apiError(400, { error_code: "json_too_deep" }) as Error | null };
    const state = closedFor("document_too_deep");
    const { hook, updatePageDescription } = setup(state, () =>
      outcome.refuse ? Promise.reject(outcome.refuse) : Promise.resolve()
    );
    await pressCtrlS();
    expect(hook.result.current.saveLimit).toBe("json_too_deep");
    expect(hook.result.current.isSavingAfterClose).toBe(false);

    outcome.refuse = null;
    await pressCtrlS();
    // The editor re-renders with the same close.
    hook.rerender({ collaborationState: state });
    expect(updatePageDescription).toHaveBeenCalledTimes(2);
    expect(hook.result.current.isSavingAfterClose).toBe(true);
    expect(
      fallback.getPageLimit(state, hook.result.current.saveLimit, hook.result.current.resumedAfterClose)
    ).toBeNull();

    await wait(30_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(3);
    expect(hook.result.current.isSavingAfterClose).toBe(true);
  });

  it("hides the saving notice when the autosave stops because the page became read-only", async () => {
    const outcome = { refuse: null as Error | null };
    const { hook, updatePageDescription, state } = await resume(outcome);
    expect(hook.result.current.isSavingAfterClose).toBe(true);

    hook.rerender({ collaborationState: state, nextPage: { isContentEditable: false } });
    await wait(60_000);

    expect(hook.result.current.isSavingAfterClose).toBe(false);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });

  it("ends with the close it applied to", async () => {
    const outcome = { refuse: null as Error | null };
    const { hook, updatePageDescription } = await resume(outcome);

    hook.rerender({ collaborationState: SYNCED });
    expect(hook.result.current.resumedAfterClose).toBe(false);
    hook.rerender({ collaborationState: closedFor("document_too_deep") });
    await wait(5 * 60_000);

    expect(hook.result.current.resumedAfterClose).toBe(false);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });

  it("shows the limit before any save succeeds", () => {
    expect(fallback.getPageLimit(closedFor("document_too_large"), null, false)).toBe("content_too_large");
  });
});

describe("usePageFallback when live sync comes back", () => {
  it("clears the warning after five transient failures, without a request", async () => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(apiError(503)));
    await wait(31_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(5);
    expect(hook.result.current.saveWarning).toBe("not_saving");

    hook.rerender({ collaborationState: SYNCED });
    await wait(10 * 60_000);

    expect(hook.result.current.saveWarning).toBeNull();
    expect(updatePageDescription).toHaveBeenCalledTimes(5);
  });

  it.each([
    ["403", apiError(403), "saveWarning"],
    ["401", apiError(401), "saveWarning"],
    ["413", apiError(413), "saveLimit"],
  ] as const)("clears the banner a %s stop set", async (_label, error, field) => {
    const { hook } = setup(LOST, () => Promise.reject(error));
    await wait(0);
    expect(hook.result.current[field]).not.toBeNull();

    hook.rerender({ collaborationState: SYNCED });

    expect(hook.result.current[field]).toBeNull();
  });

  it("after live sync is back, starts the next loss without the stop or the old failures", async () => {
    let fail = true;
    const { hook, updatePageDescription } = setup(LOST, () =>
      fail ? Promise.reject(apiError(503)) : Promise.resolve()
    );
    await wait(31_000);
    hook.rerender({ collaborationState: SYNCED });
    await wait(0);

    hook.rerender({ collaborationState: { ...LOST, stage: { ...LOST.stage } } as CollaborationState });
    await wait(0);
    expect(updatePageDescription).toHaveBeenCalledTimes(6);
    // One failure in the new episode: retrying, no warning yet.
    expect(hook.result.current.saveWarning).toBeNull();
    fail = false;
    await wait(2_000);
    expect(updatePageDescription).toHaveBeenCalledTimes(7);
  });

  it("counts failures across repeated losses of the connection", async () => {
    let fail = true;
    const { hook, updatePageDescription } = setup(LOST, () =>
      fail ? Promise.reject(apiError(503)) : Promise.resolve()
    );
    const RECONNECTING = {
      stage: { kind: "reconnecting", attempt: 1 },
      isServerSynced: false,
      isServerDisconnected: false,
    } as CollaborationState;
    const cycle = async () => {
      // A tab focus tries the socket again, which fails again within a second.
      hook.rerender({ collaborationState: RECONNECTING });
      hook.rerender({ collaborationState: { ...LOST, stage: { ...LOST.stage } } as CollaborationState });
      await wait(1_000);
    };

    await wait(1_000);
    await cycle();
    await cycle();
    await cycle();
    expect(updatePageDescription).toHaveBeenCalledTimes(4);
    expect(hook.result.current.saveWarning).toBeNull();
    await cycle();
    expect(updatePageDescription).toHaveBeenCalledTimes(5);
    expect(hook.result.current.saveWarning).toBe("not_saving");
    // A new loss alone does not clear it.
    await cycle();
    expect(hook.result.current.saveWarning).toBe("not_saving");

    // A success clears it.
    fail = false;
    await cycle();
    expect(hook.result.current.saveWarning).toBeNull();
  });

  it("clears the accumulated warning when live sync is back", async () => {
    const { hook } = setup(LOST, () => Promise.reject(apiError(503)));
    await wait(31_000);
    expect(hook.result.current.saveWarning).toBe("not_saving");

    hook.rerender({ collaborationState: SYNCED });
    expect(hook.result.current.saveWarning).toBeNull();

    // The count starts over after live sync: one failure shows nothing.
    hook.rerender({ collaborationState: { ...LOST, stage: { ...LOST.stage } } as CollaborationState });
    await wait(0);
    expect(hook.result.current.saveWarning).toBeNull();
  });

  it("clears the banners when the page changes", async () => {
    const { hook } = setup(LOST, () => Promise.reject(apiError(403)));
    await wait(0);
    expect(hook.result.current.saveWarning).toBe("not_saving");

    hook.rerender({ collaborationState: LOST, nextPage: { id: "page-2" } });
    expect(hook.result.current.saveWarning).toBeNull();
  });

  it("keeps the limit of a refusing close: that close does not reconnect", () => {
    expect(fallback.getPageLimit(closedFor("document_too_deep"), null, false)).toBe("json_too_deep");
  });

  it("does not skip the first attempt of a later loss after a resume", async () => {
    const closed = closedFor("document_too_deep");
    const { hook, updatePageDescription } = setup(closed, () => Promise.resolve());
    // The save succeeds and the stage changes before the resume renders: the
    // skip it set must not survive the stage change.
    await act(async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true }));
      await vi.advanceTimersByTimeAsync(600);
      hook.rerender({ collaborationState: SYNCED });
    });
    expect(updatePageDescription).toHaveBeenCalledTimes(1);

    hook.rerender({ collaborationState: { ...LOST, stage: { ...LOST.stage } } as CollaborationState });
    await wait(0);

    expect(updatePageDescription).toHaveBeenCalledTimes(2);
  });
});

describe("usePageFallback on a page the user cannot edit", () => {
  it.each([
    ["a read-only role or guest", LOST],
    ["a locked or archived page", LOST],
    ["a resumed limit close", closedFor("document_too_deep")],
  ])("sends nothing for %s, also on Ctrl+S", async (_label, state) => {
    // isContentEditable is false for a viewer or guest and for a locked or archived page.
    const { hook, updatePageDescription, fetchPageDescription } = setup(state, () => Promise.resolve(), false);

    await wait(10 * 60_000);
    await pressCtrlS();
    hook.rerender({ collaborationState: SYNCED });
    hook.rerender({ collaborationState: { ...LOST, stage: { ...LOST.stage } } as CollaborationState });
    await wait(5 * 60_000);

    expect(fetchPageDescription).not.toHaveBeenCalled();
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it.each([
    ["locked", { error_code: 4701, error_message: "PAGE_LOCKED" }],
    ["archived", { error_code: 4702, error_message: "PAGE_ARCHIVED" }],
  ])("stops on a %s refusal that races the page state", async (_label, data) => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(apiError(400, data)));

    await wait(10 * 60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(1);
    expect(hook.result.current.saveLimit).toBeNull();
  });
});

// The live server's realtime error event (apps/live/src/utils/broadcast-error.ts).
const notice = (code: string, overrides: Record<string, unknown> = {}) =>
  JSON.stringify({
    action: "error",
    affectedPages: { currentPage: "page-1", parentPage: null, descendantPages: [] },
    data: { error_type: "store", error_code: code, error_message: "refused" },
    ...overrides,
  });

describe("usePageFallback on a page locked or archived meanwhile", () => {
  it.each([
    ["locked", { error_code: 4701, error_message: "PAGE_LOCKED" }, "page_locked", { is_locked: true }],
    [
      "archived",
      { error_code: 4702, error_message: "PAGE_ARCHIVED" },
      "page_archived",
      { archived_at: expect.any(String) },
    ],
    ["locked (message only)", { error_message: "PAGE_LOCKED" }, "page_locked", { is_locked: true }],
  ])("a %s refusal marks the page and says so", async (_label, data, warning, fields) => {
    const { hook, page, updatePageDescription } = setup(LOST, () => Promise.reject(apiError(400, data)));

    await wait(0);

    expect(hook.result.current.saveWarning).toBe(warning);
    expect(page.mutateProperties).toHaveBeenCalledWith(fields);
    // The page is read-only from now on: nothing is sent again, Ctrl+S included.
    hook.rerender({ collaborationState: LOST, nextPage: { isContentEditable: false } });
    await wait(10 * 60_000);
    await pressCtrlS();
    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });

  it("keeps the warning when live sync is back and ends it once the page is unlocked", async () => {
    const { hook } = setup(LOST, () => Promise.reject(apiError(400, { error_code: 4701 })));
    await wait(0);

    hook.rerender({ collaborationState: SYNCED, nextPage: { isContentEditable: false } });
    expect(hook.result.current.saveWarning).toBe("page_locked");

    hook.rerender({ collaborationState: SYNCED, nextPage: { is_locked: false } });
    expect(hook.result.current.saveWarning).toBeNull();
  });

  it.each([
    ["page_locked", { is_locked: true }],
    ["page_archived", { archived_at: expect.any(String) }],
  ])("the live server's %s notice marks the page and says so", async (code, fields) => {
    const realtime = createRealtime();
    const { hook, page, updatePageDescription } = setup(SYNCED, () => Promise.resolve(), true, {
      editor: { editorRef: realtime.editorRef },
    });

    await realtime.send(notice(code));

    expect(hook.result.current.saveWarning).toBe(code);
    expect(page.mutateProperties).toHaveBeenCalledWith(fields);
    expect(updatePageDescription).not.toHaveBeenCalled();
  });

  it.each([
    ["another page", notice("page_locked", { affectedPages: { currentPage: "page-2" } }), true],
    ["another code", notice("content_too_large"), true],
    ["a load failure", notice("page_locked", { data: { error_type: "fetch", error_code: "page_locked" } }), true],
    ["a legacy action name", "locked", true],
    ["a user who cannot edit the page", notice("page_locked"), false],
  ])("ignores a notice for %s", async (_label, payload, canEdit) => {
    const realtime = createRealtime();
    const { hook, page } = setup(SYNCED, () => Promise.resolve(), true, {
      editor: { editorRef: realtime.editorRef },
      canCurrentUserEditPage: canEdit,
    });

    await realtime.send(payload);

    expect(hook.result.current.saveWarning).toBeNull();
    expect(page.mutateProperties).not.toHaveBeenCalled();
  });

  it("says so when the lock event reached the page first", async () => {
    const realtime = createRealtime();
    // canCurrentUserEditPage follows the role only; a locked page stays editable by role.
    const { hook, page } = setup(SYNCED, () => Promise.resolve(), false, {
      editor: { editorRef: realtime.editorRef },
      is_locked: true,
    });

    await realtime.send(notice("page_locked"));

    expect(hook.result.current.saveWarning).toBe("page_locked");
    expect(page.mutateProperties).not.toHaveBeenCalled();
  });

  it("stops listening when the page closes", () => {
    const realtime = createRealtime();
    const { hook } = setup(SYNCED, () => Promise.resolve(), true, { editor: { editorRef: realtime.editorRef } });
    expect(realtime.listeners.size).toBe(1);
    hook.unmount();
    expect(realtime.listeners.size).toBe(0);
  });
});

describe("page limit banners", () => {
  it.each([
    ["document_too_large", "content_too_large"],
    ["document_too_deep", "json_too_deep"],
  ])("a %s close sets the %s banner", (reason, limit) => {
    expect(fallback.getForceCloseLimit(closedFor(reason))).toBe(limit);
    expect(fallback.isClosedByServer(closedFor(reason))).toBe(true);
  });

  it.each([
    ["an admin close", closedFor("admin_request")],
    ["a lost connection", LOST],
    ["a synced page", SYNCED],
    ["no state", null],
  ])("%s sets no banner", (_label, state) => {
    expect(fallback.getForceCloseLimit(state)).toBeNull();
  });

  it("a manual disconnect is not a server close", () => {
    const manual = disconnected({ type: "forced-close", code: 0, message: "Manually disconnected", permanent: false });
    expect(fallback.isClosedByServer(manual)).toBe(false);
  });
});

describe("save warning banners", () => {
  it.each(Object.entries(fallback.SAVE_WARNING_MESSAGES))("%s has its own text in every locale", (_warning, key) => {
    const [section, field] = key.split(".");
    expect(Object.keys(pageLocales)).toEqual(expect.arrayContaining(["en", "de", "ja", "zh-TW"]));
    for (const locale of Object.keys(pageLocales)) {
      const text = (pageLocales[locale] as Record<string, Record<string, unknown>>)[section]?.[field];
      expect(typeof text, `${locale} ${key}`).toBe("string");
    }
    expect(new Set(Object.values(fallback.SAVE_WARNING_MESSAGES)).size).toBe(4);
  });
});
