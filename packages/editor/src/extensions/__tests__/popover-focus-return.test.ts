/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Extension } from "@tiptap/core";
import { NodeSelection, Plugin, TextSelection } from "@tiptap/pm/state";
import { Editor } from "@tiptap/react";
import { StarterKit } from "@tiptap/starter-kit";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EditorContentWrapper } from "@/components/editors/editor-content";
import { LinkViewContainer } from "@/components/editors/link-view-container";
import { CustomCalloutExtension } from "@/extensions/callout";
import { CustomImageExtension } from "@/extensions/custom-image/extension";
import { CustomLinkExtension } from "@/extensions/custom-link";
import type { TFileHandler } from "@/types";

// Where keyboard focus goes when an editor popover closes after a choice. The callout colour
// picker, the image alignment menu and the link view render their own popups, with no focus
// manager; closing one unmounts the control that held focus, and focus fell to <body>. Until
// 0.7.0-rc.2 the content wrapper hid that: any focus bubbling through it pulled focus back into
// the editor. Once it stopped doing so (for the image viewer's sake), the next key after a colour
// pick went nowhere.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const IMAGE_SRC = "https://assets.example.test/image.png";

const fileHandler = {
  assetsUploadStatus: {},
  cancel: () => {},
  checkIfAssetExists: async () => true,
  delete: async () => {},
  getAssetDownloadSrc: async () => IMAGE_SRC,
  getAssetSrc: async () => IMAGE_SRC,
  restore: async () => {},
  upload: async () => "asset",
  duplicate: async () => "asset",
  validation: { maxFileSize: 5 * 1024 * 1024 },
} as unknown as TFileHandler;

// The utility extension's storage, which the image node view reads.
const UtilityStub = Extension.create({
  name: "utility",
  addStorage() {
    return { isTouchDevice: false, assetsUploadStatus: {} };
  },
});

// Stands in for the browser's typing path: a printable key that reaches the editor inserts that
// character at the selection. A key that does not reach the editor changes nothing.
const TypingStub = Extension.create({
  name: "typingStub",
  addProseMirrorPlugins() {
    return [
      new Plugin({
        props: {
          handleKeyDown: (view, event) => {
            if (event.key.length !== 1) return false;
            view.dispatch(view.state.tr.insertText(event.key));
            return true;
          },
        },
      }),
    ];
  },
});

// An image node a callout can hold.
const IMAGE_NODE = {
  type: "imageComponent",
  attrs: {
    id: "22222222-2222-4222-8222-222222222222",
    src: "asset-2",
    width: "300px",
    height: "150px",
    aspectRatio: 2,
    status: "uploaded",
  },
};

// A callout between two paragraphs, holding the given blocks.
const calloutWith = (content: object[]) => ({
  type: "doc",
  content: [
    { type: "paragraph", content: [{ type: "text", text: "before" }] },
    { type: "calloutComponent", content },
    { type: "paragraph", content: [{ type: "text", text: "after" }] },
  ],
});

const imageExtension = () => CustomImageExtension({ fileHandler, isEditable: true }) as unknown as Extension;

let root: Root | undefined;
let editor: Editor | undefined;

const mount = async (content: object | string, extensions: Extension[] = [], tabIndex?: number) => {
  const host = document.createElement("div");
  document.body.append(host);
  const mounted = new Editor({
    extensions: [StarterKit.configure({ link: false }), UtilityStub, TypingStub, ...extensions],
    content,
  });
  editor = mounted;
  root = createRoot(host);
  await act(async () => {
    root?.render(
      createElement(
        "div",
        { className: "editor-container" },
        createElement(EditorContentWrapper, { editor: mounted, id: "description", tabIndex })
      )
    );
  });
  return host;
};

// A pointer click: the control takes focus, then the click runs. Returns what held focus as soon
// as the click handler returned, before any frame passed: a focus return that waits for the next
// frame leaves a gap in which a key goes to <body> and is lost.
const click = async (target: HTMLElement) => {
  let focusedAtOnce: Element | null = null;
  await act(async () => {
    target.focus();
    target.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
    focusedAtOnce = document.activeElement;
  });
  return focusedAtOnce;
};

// One key, sent to whatever holds focus.
const type = async (key: string) => {
  await act(async () => {
    (document.activeElement ?? document.body).dispatchEvent(
      new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })
    );
  });
};

const button = (label: string) => document.querySelector<HTMLButtonElement>(`button[aria-label='${label}']`);

afterEach(async () => {
  vi.restoreAllMocks();
  await act(async () => root?.unmount());
  editor?.destroy();
  document.body.innerHTML = "";
  root = undefined;
  editor = undefined;
});

describe("the callout colour picker", () => {
  const CALLOUT = {
    type: "doc",
    content: [
      { type: "paragraph", content: [{ type: "text", text: "before" }] },
      {
        type: "calloutComponent",
        content: [{ type: "paragraph", content: [{ type: "text", text: "note" }] }],
      },
      { type: "paragraph", content: [{ type: "text", text: "after" }] },
    ],
  };

  const calloutText = () => {
    let text: string | undefined;
    editor!.state.doc.descendants((node) => {
      if (node.type.name === "calloutComponent") text = node.textContent;
    });
    return text;
  };

  const calloutBackground = () => {
    let background: unknown;
    editor!.state.doc.descendants((node) => {
      if (node.type.name === "calloutComponent") background = node.attrs["data-background"];
    });
    return background;
  };

  const pickColour = async (label: string) => {
    const trigger = [...document.querySelectorAll<HTMLButtonElement>("button")].find(
      (candidate) => candidate.textContent?.trim() === "Color"
    );
    expect(trigger).toBeDefined();
    await click(trigger!);
    const swatch = button(label);
    expect(swatch).not.toBeNull();
    return click(swatch!);
  };

  it("returns focus to the editor when a colour is picked, and the next key lands in the callout", async () => {
    await mount(CALLOUT, [CustomCalloutExtension as unknown as Extension]);
    // The caret at the end of the callout's text, where the user was typing.
    editor!.commands.setTextSelection(14);
    editor!.view.focus();

    const focusedAtOnce = await pickColour("Peach background color");

    expect(focusedAtOnce).toBe(editor!.view.dom);
    expect(calloutBackground()).toBe("peach");
    expect(button("Peach background color")).toBeNull();
    expect(document.activeElement).toBe(editor!.view.dom);

    await type("/");
    expect(calloutText()).toBe("note/");
  });

  it("puts the caret inside the callout when it was elsewhere", async () => {
    await mount(CALLOUT, [CustomCalloutExtension as unknown as Extension]);
    editor!.commands.setTextSelection(3);

    await pickColour("Clear background color");

    expect(document.activeElement).toBe(editor!.view.dom);
    await type("x");
    expect(calloutText()).toBe("notex");
    expect(editor!.state.doc.firstChild!.textContent).toBe("before");
  });

  it("does not replace a node-selected callout with the next key", async () => {
    await mount(CALLOUT, [CustomCalloutExtension as unknown as Extension]);
    editor!.commands.setNodeSelection(editor!.state.doc.firstChild!.nodeSize);

    await pickColour("Green background color");

    expect(document.activeElement).toBe(editor!.view.dom);
    await type("x");
    // The callout is still there, with the key typed into its text.
    expect(calloutText()?.length).toBe(5);
    expect(calloutText()?.replace("x", "")).toBe("note");
  });

  const countNodes = (name: string) => {
    let count = 0;
    editor!.state.doc.descendants((node) => {
      if (node.type.name === name) count++;
    });
    return count;
  };

  it.each([
    ["an image", IMAGE_NODE, "imageComponent"],
    ["a divider", { type: "horizontalRule" }, "horizontalRule"],
  ])("never node-selects %s that ends the callout", async (_name, trailing, nodeName) => {
    await mount(calloutWith([{ type: "paragraph", content: [{ type: "text", text: "note" }] }, trailing]), [
      CustomCalloutExtension as unknown as Extension,
      imageExtension(),
    ]);
    // The caret outside the callout, so the pick has to place it.
    editor!.commands.setTextSelection(3);

    await pickColour("Peach background color");

    expect(editor!.state.selection).not.toBeInstanceOf(NodeSelection);
    expect(editor!.state.selection).toBeInstanceOf(TextSelection);
    expect(editor!.state.selection.empty).toBe(true);
    expect(document.activeElement).toBe(editor!.view.dom);
    await type("x");
    expect(countNodes(nodeName)).toBe(1);
    expect(calloutText()).toBe("notex");
  });

  it("keeps focus on the colour button when the callout holds no text", async () => {
    await mount(calloutWith([IMAGE_NODE]), [CustomCalloutExtension as unknown as Extension, imageExtension()]);
    editor!.commands.setTextSelection(3);

    await pickColour("Peach background color");

    const trigger = [...document.querySelectorAll<HTMLButtonElement>("button")].find(
      (candidate) => candidate.textContent?.trim() === "Color"
    );
    expect(document.activeElement).toBe(trigger);
    expect(editor!.state.selection.from).toBe(3);
    expect(calloutBackground()).toBe("peach");
    await type("x");
    expect(countNodes("imageComponent")).toBe(1);
  });

  it("leaves focus in the logo picker's search when it opens", async () => {
    // The picker loads its emoji data over the network; keep it pending.
    vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise<Response>(() => {}));
    await mount(CALLOUT, [CustomCalloutExtension as unknown as Extension]);
    editor!.commands.setTextSelection(14);
    editor!.view.focus();

    const logoTrigger = document.querySelector<HTMLButtonElement>(".editor-callout-component button")!;
    await click(logoTrigger);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60));
    });

    expect(document.activeElement?.tagName).toBe("INPUT");
    expect(document.activeElement).not.toBe(editor!.view.dom);
  });
});

describe("the image alignment menu", () => {
  const IMAGE = {
    type: "doc",
    content: [
      {
        type: "imageComponent",
        attrs: {
          id: "11111111-1111-4111-8111-111111111111",
          src: "asset-1",
          width: "300px",
          height: "150px",
          aspectRatio: 2,
          status: "uploaded",
        },
      },
      { type: "paragraph", content: [{ type: "text", text: "after" }] },
    ],
  };

  it("returns focus to its trigger when an alignment is picked", async () => {
    const host = await mount(IMAGE, [CustomImageExtension({ fileHandler, isEditable: true }) as unknown as Extension]);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60));
    });
    // The toolbar shows once the image has loaded and taken its initial size.
    const img = host.querySelector<HTMLImageElement>("img.image-component")!;
    Object.defineProperty(img, "naturalWidth", { value: 400 });
    Object.defineProperty(img, "naturalHeight", { value: 200 });
    await act(async () => {
      img.dispatchEvent(new Event("load"));
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60));
    });
    // The image is node-selected, as it is after a click on it.
    editor!.commands.setNodeSelection(0);

    const trigger = button("Align image");
    expect(trigger).not.toBeNull();
    await click(trigger!);
    const focusedAtOnce = await click(button("Align image center")!);

    expect(focusedAtOnce).toBe(trigger);
    expect(button("Align image center")).toBeNull();
    // The trigger, not the editor: with the image node-selected, the next key would replace it.
    expect(document.activeElement).toBe(trigger);
    let alignment: unknown;
    editor!.state.doc.descendants((node) => {
      if (node.type.name === "imageComponent") alignment = node.attrs.alignment;
    });
    expect(alignment).toBe("center");
  });
});

describe("the link edit view", () => {
  const openEditView = async () => {
    const host = document.createElement("div");
    document.body.append(host);
    const mounted = new Editor({
      extensions: [StarterKit.configure({ link: false }), TypingStub, CustomLinkExtension],
      content: '<p>see <a href="https://example.com/a">the docs</a> here</p>',
    });
    editor = mounted;
    const containerRef = { current: null as HTMLDivElement | null };
    root = createRoot(host);
    await act(async () => {
      root?.render(
        createElement(
          "div",
          { ref: containerRef },
          createElement(EditorContentWrapper, { editor: mounted, id: "description" }),
          createElement(LinkViewContainer, { editor: mounted, containerRef })
        )
      );
    });
    await act(async () => {
      mounted.view.dom.querySelector("a")!.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    });
    await click(button("Edit link")!);
    const [urlInput] = [...document.querySelectorAll<HTMLInputElement>("input")];
    expect(urlInput).toBeDefined();
    await act(async () => urlInput!.focus());
    return urlInput!;
  };

  it("returns focus to the editor when the edit is applied with Enter", async () => {
    const urlInput = await openEditView();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    await act(async () => {
      setter?.call(urlInput, "https://example.org/b");
      urlInput.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => {
      urlInput.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    });

    expect(document.querySelector("input")).toBeNull();
    expect(document.activeElement).toBe(editor!.view.dom);
  });

  it("returns focus to the editor when the edit view is dismissed with Escape", async () => {
    const urlInput = await openEditView();
    await act(async () => {
      urlInput.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    });

    expect(document.querySelector("input")).toBeNull();
    expect(document.activeElement).toBe(editor!.view.dom);
  });
});

describe("the content wrapper", () => {
  it("hands focus to the editor at once when it takes focus itself", async () => {
    const host = await mount("<p>hello</p>", [], 0);
    editor!.commands.setTextSelection(6);
    const wrapper = host.querySelector<HTMLElement>("[tabindex='0']")!;

    let focusedAtOnce: Element | null = null;
    await act(async () => {
      wrapper.focus();
      focusedAtOnce = document.activeElement;
    });
    expect(focusedAtOnce).toBe(editor!.view.dom);

    await type("!");
    expect(editor!.state.doc.textContent).toBe("hello!");
  });
});
