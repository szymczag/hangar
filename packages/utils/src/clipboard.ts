/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// The async Clipboard API exists only in a secure context. Hangar is often served over plain http
// on a LAN, where `navigator.clipboard` is undefined, so every copy needs the execCommand fallback.
// The fallback selects a temporary textarea, which takes focus and the document selection away from
// whatever held them (in the editor: the caret). Both are put back before the copy returns, so an
// editor keeps its caret and the next key lands where it would have.

type TFieldSelection = {
  start: number | null;
  end: number | null;
  direction: "forward" | "backward" | "none" | null;
};

type TSavedFocus = {
  element: HTMLElement | null;
  ranges: Range[];
  field: TFieldSelection | null;
};

const isTextField = (element: Element | null): element is HTMLInputElement | HTMLTextAreaElement =>
  element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement;

const saveFocus = (): TSavedFocus => {
  const active = document.activeElement;
  const element = active instanceof HTMLElement && active !== document.body ? active : null;

  let field: TFieldSelection | null = null;
  if (isTextField(element)) {
    try {
      field = { start: element.selectionStart, end: element.selectionEnd, direction: element.selectionDirection };
    } catch {
      // Input types without a text selection (checkbox, number) throw on read; nothing to restore.
      field = null;
    }
  }

  const ranges: Range[] = [];
  const selection = document.getSelection();
  if (selection) {
    for (let index = 0; index < selection.rangeCount; index += 1) {
      ranges.push(selection.getRangeAt(index).cloneRange());
    }
  }

  return { element, ranges, field };
};

// Each step is guarded on its own: the copy already happened, so a restore that throws (an element
// removed meanwhile, a field type without a selection) must never turn it into a failure.
const restoreFocus = ({ element, ranges, field }: TSavedFocus) => {
  try {
    if (element?.isConnected && document.activeElement !== element) {
      element.focus({ preventScroll: true });
    }
  } catch {
    // Focus could not move back; the selection below is still worth restoring.
  }

  if (isTextField(element) && field && field.start !== null && field.end !== null) {
    try {
      element.setSelectionRange(field.start, field.end, field.direction ?? undefined);
    } catch {
      // The field no longer supports a selection; focus alone is the best we can do.
    }
    return;
  }

  // A contenteditable (ProseMirror) keeps its caret in the document selection. Put the same ranges
  // back, after the focus call, which may itself have moved the caret to the start. A range whose
  // nodes left the document meanwhile is skipped.
  try {
    const selection = document.getSelection();
    if (!selection) return;
    selection.removeAllRanges();
    for (const range of ranges) {
      if (!range.startContainer.isConnected || !range.endContainer.isConnected) continue;
      try {
        selection.addRange(range);
      } catch {
        // One range the browser refuses does not stop the others.
      }
    }
  } catch {
    // No selection API to restore into.
  }
};

/**
 * @description Copies text through a temporary, off-screen, readonly textarea and
 * `document.execCommand("copy")`, then restores the focus and selection it took.
 * Only the textarea's `value` is set, so no markup is parsed (Trusted Types safe).
 * @param {string} text - Text to copy
 * @returns {boolean} true when the browser reported a successful copy
 */
export const fallbackCopyTextToClipboard = (text: string): boolean => {
  if (text === "" || typeof document === "undefined" || !document.body) return false;

  const saved = saveFocus();
  const textArea = document.createElement("textarea");
  textArea.value = text;
  // readonly keeps on-screen keyboards closed and the field out of form autofill. No aria-hidden:
  // the textarea takes focus for the copy, and a focused aria-hidden element is an a11y error.
  textArea.setAttribute("readonly", "");
  textArea.tabIndex = -1;
  // Off-screen and fixed, so selecting it neither shows it nor scrolls the page.
  textArea.style.position = "fixed";
  textArea.style.top = "0";
  textArea.style.left = "-9999px";
  textArea.style.opacity = "0";
  textArea.style.pointerEvents = "none";

  let copied = false;
  document.body.appendChild(textArea);
  try {
    textArea.focus({ preventScroll: true });
    textArea.select();
    textArea.setSelectionRange(0, text.length);
    // execCommand is deprecated, but it is the only copy path outside a secure context.
    copied = document.execCommand("copy");
  } catch {
    copied = false;
  } finally {
    try {
      textArea.remove();
    } catch {
      // Already gone.
    }
    restoreFocus(saved);
  }
  return copied;
};

/**
 * @description Copies text to the clipboard. Uses the async Clipboard API when the page has it
 * (a secure context) and falls back to `execCommand("copy")` when it is missing or refuses.
 * @param {string} text - Text to copy
 * @returns {Promise<void>} Resolves once the text is on the clipboard; rejects when every path failed,
 * so callers show "Copied" only on success. Empty text rejects too: nothing would be copied, and
 * execCommand reports success for an empty selection.
 * @example
 * await copyTextToClipboard("Hello, World!") // copies "Hello, World!" to clipboard
 */
export const copyTextToClipboard = async (text: string): Promise<void> => {
  if (text === "") throw new Error("Nothing to copy");
  const clipboard = typeof navigator === "undefined" ? undefined : navigator.clipboard;
  if (typeof clipboard?.writeText === "function") {
    try {
      await clipboard.writeText(text);
      return;
    } catch {
      // Denied (permissions policy, document not focused): try the fallback before giving up.
    }
  }
  if (!fallbackCopyTextToClipboard(text)) {
    throw new Error("Copying to the clipboard failed");
  }
};
