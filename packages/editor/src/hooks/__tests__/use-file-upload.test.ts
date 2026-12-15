/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useUploader } from "../use-file-upload";

// `onUploadError` removes the placeholder node, so it is for a failed upload only: an error in
// `onUpload`, after the asset exists, must leave the node alone.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type TUploaderArgs = Parameters<typeof useUploader>[0];

let root: Root;
let container: HTMLDivElement;
let uploader: ReturnType<typeof useUploader>;

function Harness(args: TUploaderArgs) {
  uploader = useUploader(args);
  return null;
}

const file = () => new File([new Uint8Array([137, 80, 78, 71])], "image.png", { type: "image/png" });

const mount = async (overrides: Partial<TUploaderArgs>) => {
  const args: TUploaderArgs = {
    acceptedMimeTypes: ["image/png"],
    editorCommand: async () => "asset-1",
    maxFileSize: 1024,
    onInvalidFile: vi.fn(),
    onUpload: vi.fn(),
    onUploadError: vi.fn(),
    ...overrides,
  };
  await act(async () => root.render(createElement(Harness, args)));
  return args;
};

beforeEach(() => {
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  vi.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.restoreAllMocks();
});

describe("useUploader", () => {
  it("reports an upload that rejects", async () => {
    const failure = new Error("Asset upload failed.");
    const args = await mount({
      editorCommand: async () => {
        throw failure;
      },
    });

    await act(async () => uploader.uploadFile(file()));

    expect(args.onUploadError).toHaveBeenCalledTimes(1);
    expect(args.onUploadError).toHaveBeenCalledWith(failure, expect.any(File));
    expect(args.onUpload).not.toHaveBeenCalled();
  });

  it("reports an upload that returns no asset id", async () => {
    const args = await mount({ editorCommand: async () => undefined });

    await act(async () => uploader.uploadFile(file()));

    expect(args.onUploadError).toHaveBeenCalledTimes(1);
    expect(args.onUpload).not.toHaveBeenCalled();
  });

  it("does not report an error thrown by onUpload after a successful upload", async () => {
    const onUpload = vi.fn(() => {
      throw new Error("cursor placement failed");
    });
    const args = await mount({ onUpload });

    await act(async () => uploader.uploadFile(file()));

    expect(onUpload).toHaveBeenCalledWith("asset-1", expect.any(File));
    expect(args.onUploadError).not.toHaveBeenCalled();
    expect(uploader.isUploading).toBe(false);
  });
});
