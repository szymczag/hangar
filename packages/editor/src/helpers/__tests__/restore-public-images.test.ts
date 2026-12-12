/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Editor, Node } from "@tiptap/core";
import { StarterKit } from "@tiptap/starter-kit";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CORE_EXTENSIONS } from "@/constants/extension";
import { restorePublicImages } from "@/helpers/image-helpers";

// Image nodes as stored content gives them: a type name and a src.
const imageNode = (name: string) =>
  Node.create({
    name,
    group: "block",
    atom: true,
    addAttributes: () => ({ src: { default: null } }),
    parseHTML: () => [{ tag: `img[data-node="${name}"]` }],
    renderHTML: ({ HTMLAttributes }) => ["img", { ...HTMLAttributes, "data-node": name }],
  });

const LEGACY_SRC =
  "https://cdn.example/0b7f5c1e-3f0a-4d4b-9a51-6a7c2e8f9d10/1f0e2d3c4b5a69788796a5b4c3d2e1f0-image.png";
const CRAFTED_SRCS = [
  "https://cdn.example/ws-id/..",
  "https://cdn.example/ws-id/a\\..\\..\\users\\me",
  "https://cdn.example/ws-id/..%2f..%2fusers%2fme",
  "https://cdn.example/ws-id/%2e%2e/%2e%2e/users/me",
];

const image = (name: string, src: string) => `<img data-node="${name}" src="${src.replace(/\\/g, "&#92;")}">`;

let editor: Editor | undefined;

afterEach(() => {
  editor?.destroy();
  editor = undefined;
});

describe("restorePublicImages", () => {
  it("restores in a read-only editor only the image sources that hold a plain legacy asset key", async () => {
    editor = new Editor({
      editable: false,
      extensions: [StarterKit, imageNode(CORE_EXTENSIONS.IMAGE), imageNode(CORE_EXTENSIONS.CUSTOM_IMAGE)],
      content: [
        image(CORE_EXTENSIONS.IMAGE, LEGACY_SRC),
        ...CRAFTED_SRCS.map((src) => image(CORE_EXTENSIONS.IMAGE, src)),
        ...CRAFTED_SRCS.map((src) => image(CORE_EXTENSIONS.CUSTOM_IMAGE, src)),
      ].join(""),
    });
    // every crafted source reached the document
    const sources: string[] = [];
    editor.state.doc.descendants((node) => void (node.attrs.src && sources.push(node.attrs.src)));
    expect(sources).toEqual([LEGACY_SRC, ...CRAFTED_SRCS, ...CRAFTED_SRCS]);

    const restore = vi.fn(async () => undefined);
    restorePublicImages(editor, restore);
    await Promise.resolve();

    expect(restore.mock.calls).toEqual([[LEGACY_SRC]]);
  });
});
