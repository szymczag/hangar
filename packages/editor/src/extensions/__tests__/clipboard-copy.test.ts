/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Extension } from "@tiptap/core";
import { Plugin } from "@tiptap/pm/state";
import { Editor } from "@tiptap/react";
import { StarterKit } from "@tiptap/starter-kit";
import { common, createLowlight } from "lowlight";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { copyTextToClipboard } from "@plane/utils";
import { EditorContentWrapper } from "@/components/editors/editor-content";
import { LinkViewContainer } from "@/components/editors/link-view-container";
import { CustomCodeBlockExtension } from "@/extensions/code";
import { CustomLinkExtension } from "@/extensions/custom-link";

// Copying outside a secure context. Hangar is often served over plain http on a LAN, where
// `navigator.clipboard` is undefined. The code block's copy button and the link preview's copy
// button called `navigator.clipboard.writeText` directly and did nothing there. They now go through
// `copyTextToClipboard` from @plane/utils, which falls back to a temporary textarea and
// `execCommand("copy")` and puts focus and the caret back where they were.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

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

type TExecCall = { command: string; text: string | null; readOnly: boolean; activeIsTextArea: boolean };

let execCalls: TExecCall[] = [];
let execResult: boolean | Error = true;
// Runs inside execCommand, to change the page while the textarea holds focus.
let onExec: (() => void) | undefined;

// happy-dom has no clipboard behind execCommand. Record what would have been copied: the
// selected textarea's value at the moment of the call.
const installExecCommand = () => {
  execCalls = [];
  execResult = true;
  onExec = undefined;
  Object.defineProperty(document, "execCommand", {
    configurable: true,
    writable: true,
    value: vi.fn((command: string) => {
      const active = document.activeElement;
      const isTextArea = active instanceof HTMLTextAreaElement;
      execCalls.push({
        command,
        text: isTextArea ? active.value.slice(active.selectionStart, active.selectionEnd) : null,
        readOnly: isTextArea && active.readOnly,
        activeIsTextArea: isTextArea,
      });
      onExec?.();
      if (execResult instanceof Error) throw execResult;
      return execResult;
    }),
  });
};

// An insecure context: the async Clipboard API is absent.
const removeClipboard = () => {
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
};

const setClipboard = (writeText: (text: string) => Promise<void>) => {
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
};

let root: Root | undefined;
let editor: Editor | undefined;

// A browser moves the document selection to a textarea it selects, so the editor's caret is gone
// until something puts it back. happy-dom keeps a textarea's selection apart from the document's;
// make it behave like a browser, or a missing restore would go unnoticed.
const moveDocumentSelectionOnSelect = () => {
  const select = HTMLTextAreaElement.prototype.select;
  vi.spyOn(HTMLTextAreaElement.prototype, "select").mockImplementation(function (this: HTMLTextAreaElement) {
    select.call(this);
    document.getSelection()?.selectAllChildren(this);
  });
};

beforeEach(() => {
  installExecCommand();
  removeClipboard();
  moveDocumentSelectionOnSelect();
});

afterEach(async () => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  await act(async () => root?.unmount());
  editor?.destroy();
  document.body.innerHTML = "";
  document.getSelection()?.removeAllRanges();
  delete (navigator as { clipboard?: unknown }).clipboard;
  delete (document as { execCommand?: unknown }).execCommand;
  root = undefined;
  editor = undefined;
});

const textAreas = () => document.querySelectorAll("textarea").length;

describe("copyTextToClipboard", () => {
  it("falls back to execCommand when navigator.clipboard is undefined and restores the focused field", async () => {
    const input = document.createElement("input");
    input.value = "abcdef";
    document.body.append(input);
    input.focus();
    input.setSelectionRange(2, 4);

    await expect(copyTextToClipboard("hello")).resolves.toBeUndefined();

    expect(execCalls).toEqual([{ command: "copy", text: "hello", readOnly: true, activeIsTextArea: true }]);
    expect(textAreas()).toBe(0);
    expect(document.activeElement).toBe(input);
    expect([input.selectionStart, input.selectionEnd]).toEqual([2, 4]);
  });

  it("puts a contenteditable caret back after the fallback", async () => {
    const editable = document.createElement("div");
    editable.contentEditable = "true";
    editable.textContent = "abcdef";
    document.body.append(editable);
    editable.focus();
    const text = editable.firstChild!;
    document.getSelection()!.collapse(text, 3);

    await expect(copyTextToClipboard("hello")).resolves.toBeUndefined();

    expect(execCalls.map((call) => call.text)).toEqual(["hello"]);
    expect(document.activeElement).toBe(editable);
    const selection = document.getSelection()!;
    expect([selection.anchorNode, selection.anchorOffset, selection.isCollapsed]).toEqual([text, 3, true]);
  });

  it("uses navigator.clipboard when the page has it", async () => {
    const writeText = vi.fn(async () => {});
    setClipboard(writeText);

    await expect(copyTextToClipboard("hello")).resolves.toBeUndefined();

    expect(writeText).toHaveBeenCalledWith("hello");
    expect(execCalls).toEqual([]);
  });

  it("falls back to execCommand when navigator.clipboard refuses", async () => {
    setClipboard(vi.fn(async () => Promise.reject(new DOMException("denied", "NotAllowedError"))));

    await expect(copyTextToClipboard("hello")).resolves.toBeUndefined();

    expect(execCalls.map((call) => call.text)).toEqual(["hello"]);
    expect(textAreas()).toBe(0);
  });

  it("rejects when execCommand reports failure, and still cleans up and restores focus", async () => {
    const button = document.createElement("button");
    document.body.append(button);
    button.focus();
    execResult = false;

    await expect(copyTextToClipboard("hello")).rejects.toThrow();

    expect(textAreas()).toBe(0);
    expect(document.activeElement).toBe(button);
  });

  it("rejects when execCommand throws", async () => {
    execResult = new Error("not supported");

    await expect(copyTextToClipboard("hello")).rejects.toThrow();
    expect(textAreas()).toBe(0);
  });

  it("rejects when navigator.clipboard refuses and the fallback fails too", async () => {
    const writeText = vi.fn(async () => Promise.reject(new DOMException("denied", "NotAllowedError")));
    setClipboard(writeText);
    execResult = false;

    await expect(copyTextToClipboard("hello")).rejects.toThrow();

    expect(writeText).toHaveBeenCalledWith("hello");
    expect(execCalls.map((call) => call.text)).toEqual(["hello"]);
    expect(textAreas()).toBe(0);
  });

  it("skips a saved range whose nodes left the page, and still reports the copy", async () => {
    const editable = document.createElement("div");
    editable.contentEditable = "true";
    editable.textContent = "abcdef";
    document.body.append(editable);
    editable.focus();
    document.getSelection()!.collapse(editable.firstChild!, 3);
    // The caret's node goes away while the textarea holds focus.
    onExec = () => editable.remove();

    await expect(copyTextToClipboard("hello")).resolves.toBeUndefined();

    expect(textAreas()).toBe(0);
    expect(document.getSelection()!.rangeCount).toBe(0);
  });

  it("rejects empty text without touching the clipboard", async () => {
    const writeText = vi.fn(async () => {});
    setClipboard(writeText);

    await expect(copyTextToClipboard("")).rejects.toThrow();
    removeClipboard();
    await expect(copyTextToClipboard("")).rejects.toThrow();

    expect(writeText).not.toHaveBeenCalled();
    expect(execCalls).toEqual([]);
    expect(textAreas()).toBe(0);
  });

  it("never puts aria-hidden on the textarea it focuses", async () => {
    let ariaHidden: string | null | undefined;
    onExec = () => {
      ariaHidden = document.activeElement?.getAttribute("aria-hidden");
    };

    await copyTextToClipboard("hello");

    expect(ariaHidden).toBeNull();
  });
});

// The caret's DOM position, to check that a copy leaves it where it was.
const domCaret = () => {
  const selection = document.getSelection();
  return selection && selection.rangeCount > 0 ? [selection.anchorNode, selection.anchorOffset] : null;
};

const copyButton = () => document.querySelector<HTMLButtonElement>("button[aria-label^='Cop']");

const clickCopy = async () => {
  await act(async () => {
    copyButton()!.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
  });
};

describe("the code block copy button", () => {
  const CODE = "const answer = 42;";

  const mount = async () => {
    const host = document.createElement("div");
    document.body.append(host);
    const mounted = new Editor({
      extensions: [
        StarterKit.configure({ link: false, codeBlock: false }),
        CustomCodeBlockExtension.configure({ lowlight: createLowlight(common) }),
        TypingStub,
      ],
      content: {
        type: "doc",
        content: [
          { type: "paragraph", content: [{ type: "text", text: "before" }] },
          { type: "codeBlock", content: [{ type: "text", text: CODE }] },
        ],
      },
    });
    editor = mounted;
    root = createRoot(host);
    await act(async () => {
      root?.render(createElement(EditorContentWrapper, { editor: mounted, id: "description" }));
    });
    // The caret after `const` in the code, where the user was typing.
    await act(async () => {
      mounted.commands.setTextSelection(14);
      mounted.view.focus();
    });
    return mounted;
  };

  // A mouse click focuses the button first (Chromium, Firefox): focus returns to the button, and the
  // editor's selection is untouched.
  it("copies the code with navigator.clipboard undefined and returns focus to the clicked button", async () => {
    const mounted = await mount();
    const button = copyButton()!;

    await act(async () => {
      button.focus();
      button.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
    });

    expect(execCalls.map((call) => [call.command, call.text])).toEqual([["copy", CODE]]);
    expect(textAreas()).toBe(0);
    expect(copyButton()?.getAttribute("aria-label")).toBe("Copied code");
    expect(document.activeElement).toBe(button);
    expect(mounted.state.selection.from).toBe(14);
    expect(mounted.state.doc.child(1).textContent).toBe(CODE);
  });

  // A click that does not move focus (Safari does not focus buttons on click): focus and the caret
  // stay in the editor, and the next key lands at the caret.
  it("copies the code with navigator.clipboard undefined and keeps focus and caret in the editor", async () => {
    const mounted = await mount();
    const caretBefore = domCaret();
    expect(copyButton()?.getAttribute("aria-label")).toBe("Copy code");

    await clickCopy();

    expect(execCalls.map((call) => [call.command, call.text])).toEqual([["copy", CODE]]);
    expect(textAreas()).toBe(0);
    expect(copyButton()?.getAttribute("aria-label")).toBe("Copied code");
    expect(document.activeElement).toBe(mounted.view.dom);
    expect(domCaret()).toEqual(caretBefore);
    expect(mounted.state.selection.from).toBe(14);

    // The next key lands at the caret, not at the start of the document.
    await act(async () => {
      mounted.view.dom.dispatchEvent(new KeyboardEvent("keydown", { key: "!", bubbles: true, cancelable: true }));
    });
    expect(mounted.state.doc.child(1).textContent).toBe("const! answer = 42;");
  });

  it("copies through navigator.clipboard when it exists", async () => {
    const writeText = vi.fn(async () => {});
    setClipboard(writeText);
    await mount();

    await clickCopy();

    expect(writeText).toHaveBeenCalledWith(CODE);
    expect(execCalls).toEqual([]);
    expect(copyButton()?.getAttribute("aria-label")).toBe("Copied code");
  });

  it("shows a failure state, not Copied, when the copy fails", async () => {
    execResult = false;
    const mounted = await mount();

    await clickCopy();

    expect(copyButton()?.getAttribute("aria-label")).toBe("Copy failed");
    expect(textAreas()).toBe(0);
    expect(document.activeElement).toBe(mounted.view.dom);
  });
});

describe("the link preview copy button", () => {
  const LINK_URL = "https://example.com/a";

  it("copies the link with navigator.clipboard undefined and returns focus to the editor", async () => {
    const host = document.createElement("div");
    document.body.append(host);
    const mounted = new Editor({
      extensions: [StarterKit.configure({ link: false }), TypingStub, CustomLinkExtension],
      content: `<p>see <a href="${LINK_URL}">the docs</a> here</p>`,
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
    const copy = document.querySelector<HTMLButtonElement>("button[aria-label='Copy link']");
    expect(copy).not.toBeNull();

    await act(async () => {
      copy!.focus();
      copy!.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
    });

    expect(execCalls.map((call) => [call.command, call.text])).toEqual([["copy", LINK_URL]]);
    expect(textAreas()).toBe(0);
    expect(document.querySelector("button[aria-label='Copy link']")).toBeNull();
    expect(document.activeElement).toBe(mounted.view.dom);
  });
});
