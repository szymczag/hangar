/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Extension } from "@tiptap/core";
import { closeHistory } from "@tiptap/pm/history";
import { Editor } from "@tiptap/react";
import { StarterKit } from "@tiptap/starter-kit";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EditorContentWrapper } from "@/components/editors/editor-content";
import { CustomImageExtension } from "@/extensions/custom-image/extension";
import type { TFileHandler } from "@/types";

// An image dropped into the editor uploads from its placeholder node. A failed upload removes the
// placeholder and hands the error to the host's `onUploadError`, which shows it to the user.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const UtilityStub = Extension.create({
  name: "utility",
  addStorage() {
    return { isTouchDevice: false, assetsUploadStatus: {}, uploadInProgress: false };
  },
});

let root: Root | undefined;
let editor: Editor | undefined;

const settle = async () => {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 60));
  });
};

const imageNodes = () => {
  const nodes: { src: unknown; status: unknown }[] = [];
  editor!.state.doc.descendants((node) => {
    if (node.type.name === "imageComponent") nodes.push({ src: node.attrs.src, status: node.attrs.status });
  });
  return nodes;
};

const mountAndDrop = async (upload: TFileHandler["upload"], onUploadError: TFileHandler["onUploadError"]) => {
  const fileHandler = {
    assetsUploadStatus: {},
    cancel: () => {},
    checkIfAssetExists: async () => true,
    delete: async () => {},
    getAssetDownloadSrc: async (path: string) => path,
    getAssetSrc: async (path: string) => path,
    restore: async () => {},
    upload,
    onUploadError,
    duplicate: async () => "asset",
    validation: { maxFileSize: 5 * 1024 * 1024 },
  } as unknown as TFileHandler;

  const host = document.createElement("div");
  document.body.append(host);
  const mounted = new Editor({
    extensions: [StarterKit, UtilityStub, CustomImageExtension({ fileHandler, isEditable: true })],
    content: { type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text: "before" }] }] },
  });
  editor = mounted;
  root = createRoot(host);
  await act(async () => {
    root?.render(
      createElement(
        "div",
        { className: "editor-container" },
        createElement(EditorContentWrapper, { editor: mounted, id: "description" })
      )
    );
  });

  const file = new File([new Uint8Array([137, 80, 78, 71])], "image.png", { type: "image/png" });
  await act(async () => {
    mounted.commands.insertImageComponent({ file, event: "drop", pos: mounted.state.doc.content.size });
  });
  await settle();
};

afterEach(async () => {
  await act(async () => root?.unmount());
  editor?.destroy();
  document.body.innerHTML = "";
  root = undefined;
  editor = undefined;
  vi.restoreAllMocks();
});

describe("image upload in the editor", () => {
  it("removes the placeholder and reports the error when the upload fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const failure = new Error("Asset upload failed.");
    const upload = vi.fn(async () => {
      throw failure;
    });
    const onUploadError = vi.fn();

    await mountAndDrop(upload, onUploadError);

    expect(upload).toHaveBeenCalledTimes(1);
    expect(onUploadError).toHaveBeenCalledTimes(1);
    expect(onUploadError).toHaveBeenCalledWith(failure);
    expect(imageNodes()).toEqual([]);
    expect(editor!.storage.utility.uploadInProgress).toBe(false);
  });

  it("treats an upload that returns no asset id as a failure", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const onUploadError = vi.fn();

    await mountAndDrop(async () => "", onUploadError);

    expect(onUploadError).toHaveBeenCalledTimes(1);
    expect(imageNodes()).toEqual([]);
  });

  it("keeps the node and reports nothing when the upload succeeds", async () => {
    const onUploadError = vi.fn();

    await mountAndDrop(async () => "asset-1", onUploadError);

    expect(onUploadError).not.toHaveBeenCalled();
    expect(imageNodes()).toEqual([{ src: "asset-1", status: "uploaded" }]);
  });

  it("keeps the removal out of the undo history, so undo brings back no empty placeholder", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const pending: { reject?: (error: Error) => void } = {};
    const upload = () =>
      new Promise<string>((_resolve, reject) => {
        pending.reject = reject;
      });

    await mountAndDrop(upload, vi.fn());
    expect(imageNodes()).toEqual([{ src: null, status: "uploading" }]);
    // The upload takes a while, as a real one does: the removal is not grouped with the insert.
    editor!.view.dispatch(closeHistory(editor!.state.tr));
    pending.reject?.(new Error("Asset upload failed."));
    await settle();
    expect(imageNodes()).toEqual([]);

    // Undo everything there is to undo; no step may restore an empty placeholder.
    const emptyPlaceholdersAfterEachUndo: number[] = [];
    await act(async () => {
      for (let step = 0; step < 5; step++) {
        editor!.commands.undo();
        emptyPlaceholdersAfterEachUndo.push(imageNodes().filter((image) => !image.src).length);
      }
    });
    expect(emptyPlaceholdersAfterEachUndo).toEqual([0, 0, 0, 0, 0]);
  });
});
