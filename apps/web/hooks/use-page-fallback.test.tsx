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

vi.mock("@plane/editor/lib", () => ({
  convertBinaryDataToBase64String: () => "AA==",
  getBinaryDataFromDocumentEditorHTMLString: () => new Uint8Array([0]),
}));

const disconnected = (error: Record<string, unknown>) =>
  ({ stage: { kind: "disconnected", error }, isServerSynced: false, isServerDisconnected: true }) as CollaborationState;

const LOST = disconnected({ type: "max-retries", message: "Failed to connect after 3 attempts" });
const closedFor = (reason: string) =>
  disconnected({
    type: "forced-close",
    code: 1000,
    message: "Server forced connection close",
    reason,
    permanent: true,
  });
const SYNCED = { stage: { kind: "synced" }, isServerSynced: true, isServerDisconnected: false } as CollaborationState;

const apiError = (status: number, data: unknown = {}) =>
  Object.assign(new Error("refused"), { response: { status, data } });

const setup = (state: CollaborationState, outcome: () => Promise<void>) => {
  const page = { id: "page-1", name: "Page", description_html: "<p>a</p>" };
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
    ({ collaborationState }) =>
      usePageFallback({
        editorRef: { current: editor } as never,
        fetchPageDescription,
        collaborationState,
        // New function identities on every render, as the page passes them.
        updatePageDescription: (document) => updatePageDescription(document),
        page: page as never,
      }),
    { initialProps: { collaborationState: state } }
  );
  return { hook, updatePageDescription, fetchPageDescription };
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
    ["400 json_too_deep", apiError(400, { error_code: "json_too_deep" }), "json_too_deep"],
    ["413", apiError(413), "content_too_large"],
    ["403", apiError(403), null],
    ["404", apiError(404), null],
    ["another 400", apiError(400, { detail: "invalid" }), null],
  ])("sends once after a %s and never again", async (_label, error, limit) => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(error));

    await wait(10 * 60_000);
    hook.rerender({ collaborationState: { ...LOST } });
    await wait(60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(1);
    expect(hook.result.current.saveLimit).toBe(limit);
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

  it("cancels a pending retry when the server closes the document", async () => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(apiError(502)));
    await wait(0);
    expect(updatePageDescription).toHaveBeenCalledTimes(1);

    hook.rerender({ collaborationState: closedFor("document_too_large") });
    await wait(10 * 60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });

  it("does not restart after a refusal when the connection comes back and drops again", async () => {
    const { hook, updatePageDescription } = setup(LOST, () => Promise.reject(apiError(413)));
    await wait(0);

    hook.rerender({ collaborationState: SYNCED });
    hook.rerender({ collaborationState: { ...LOST } });
    await wait(5 * 60_000);

    expect(updatePageDescription).toHaveBeenCalledTimes(1);
  });
});

describe("usePageFallback backs off on transient failures", () => {
  it.each([
    ["502", apiError(502)],
    ["a network error", new Error("Network Error")],
    ["429", apiError(429)],
  ])("retries %s with growing waits and stops after the cap", async (_label, error) => {
    const { updatePageDescription } = setup(LOST, () => Promise.reject(error));
    const calls: number[] = [];
    updatePageDescription.mockImplementation(async () => {
      calls.push(Date.now());
      throw error;
    });
    const start = Date.now();

    await wait(60 * 60_000);

    expect(calls).toHaveLength(fallback.MAX_TRANSIENT_FAILURES);
    const gaps = calls.slice(1).map((at, index) => at - calls[index]);
    expect(calls[0] - start).toBe(0);
    expect(gaps).toEqual([2_000, 4_000, 8_000, 16_000]);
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
