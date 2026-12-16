/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { AxiosError, AxiosHeaders } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CloseCode, ForceCloseReason, getForceCloseMessage } from "@/types/admin-commands";

const mocks = vi.hoisted(() => ({
  updateDescriptionBinary: vi.fn(),
  broadcastError: vi.fn(),
  forceClose: vi.fn(),
}));

vi.mock("@plane/logger", () => ({
  logger: { info: vi.fn(), warn: vi.fn(), error: vi.fn(), debug: vi.fn() },
}));
vi.mock("@plane/editor/server", () => ({
  getAllDocumentFormatsFromDocumentEditorBinaryData: () => ({
    contentBinaryEncoded: "AA==",
    contentHTML: "<p></p>",
    contentJSON: { type: "doc" },
  }),
  getBinaryDataFromDocumentEditorHTMLString: vi.fn(),
}));
vi.mock("@/services/page/handler", () => ({
  getPageService: () => ({ updateDescriptionBinary: mocks.updateDescriptionBinary }),
}));
vi.mock("@/utils/broadcast-error", () => ({ broadcastError: mocks.broadcastError }));
vi.mock("@/extensions/force-close-handler", () => ({ forceCloseDocumentAcrossServers: mocks.forceClose }));

import { storeDocument } from "@/extensions/database";

const apiError = (status: number, data: unknown) => {
  const response = {
    status,
    statusText: "",
    data,
    headers: {},
    config: { headers: new AxiosHeaders() },
  };
  return new AxiosError("Request failed", "ERR_BAD_REQUEST", response.config, undefined, response);
};

const store = () =>
  storeDocument({
    context: { documentType: "project_page", userId: "u1", workspaceSlug: "w" },
    state: new Uint8Array([0]),
    documentName: "page-1",
    instance: {},
  } as unknown as Parameters<typeof storeDocument>[0]);

describe("storeDocument errors", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("disconnects with a specific message when the API refuses the document as nested too deeply", async () => {
    mocks.updateDescriptionBinary.mockRejectedValue(
      apiError(400, { error_code: "json_too_deep", detail: "JSON parse error - nested deeper than 256 levels" })
    );

    await expect(store()).resolves.toBeUndefined();

    expect(mocks.broadcastError).toHaveBeenCalledWith(
      expect.anything(),
      "page-1",
      "Document is nested too deeply to save. Reduce the nesting of lists, tables or callouts.",
      "store",
      expect.anything(),
      "json_too_deep",
      true
    );
    expect(mocks.forceClose).toHaveBeenCalledWith(
      expect.anything(),
      "page-1",
      ForceCloseReason.DOCUMENT_TOO_DEEP,
      CloseCode.FORCE_CLOSE
    );
    expect(getForceCloseMessage(ForceCloseReason.DOCUMENT_TOO_DEEP)).toContain("Nesting limit reached");
  });

  it("keeps the too-large mapping", async () => {
    mocks.updateDescriptionBinary.mockRejectedValue(apiError(413, {}));

    await expect(store()).resolves.toBeUndefined();

    expect(mocks.broadcastError.mock.calls[0][5]).toBe("content_too_large");
    expect(mocks.forceClose).toHaveBeenCalledWith(
      expect.anything(),
      "page-1",
      ForceCloseReason.DOCUMENT_TOO_LARGE,
      CloseCode.DOCUMENT_TOO_LARGE
    );
  });

  it.each([
    ["another 400", apiError(400, { detail: "JSON parse error - the body is not valid JSON" })],
    ["a non-string code", apiError(400, { error_code: 5000 })],
    ["the code on another status", apiError(500, { error_code: "json_too_deep" })],
  ])("treats %s as a retryable save failure", async (_label, error) => {
    mocks.updateDescriptionBinary.mockRejectedValue(error);

    await expect(store()).rejects.toBeDefined();

    expect(mocks.broadcastError).toHaveBeenCalledWith(
      expect.anything(),
      "page-1",
      "Unable to save the page. Please try again.",
      "store",
      expect.anything(),
      undefined,
      false
    );
    expect(mocks.forceClose).not.toHaveBeenCalled();
  });
});
