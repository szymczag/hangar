/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Selection } from "@tiptap/pm/state";
import type { NodeViewProps } from "@tiptap/react";
import { NodeViewContent, NodeViewWrapper } from "@tiptap/react";
import { useRef, useState } from "react";
// constants
import { COLORS_LIST } from "@/constants/common";
// local components
import { CalloutBlockColorSelector } from "./color-selector";
import { CalloutBlockLogoSelector } from "./logo-selector";
// types
import type { TCalloutBlockAttributes } from "./types";
import { ECalloutAttributeNames } from "./types";
// utils
import { updateStoredBackgroundColor } from "./utils";

export type CustomCalloutNodeViewProps = NodeViewProps & {
  node: NodeViewProps["node"] & {
    attrs: TCalloutBlockAttributes;
  };
  updateAttributes: (attrs: Partial<TCalloutBlockAttributes>) => void;
};

export function CustomCalloutBlock(props: CustomCalloutNodeViewProps) {
  const { editor, getPos, node, updateAttributes } = props;
  // states
  const [isEmojiPickerOpen, setIsEmojiPickerOpen] = useState(false);
  const [isColorPickerOpen, setIsColorPickerOpen] = useState(false);
  // refs
  const colorTriggerRef = useRef<HTMLButtonElement>(null);
  // derived values
  const activeBackgroundColor = COLORS_LIST.find((c) => node.attrs["data-background"] === c.key)?.backgroundColor;

  // Picking a colour closes the popup, which unmounts the swatch that held focus and drops it on
  // <body>. Hand focus back to the editor with the caret inside this callout, the way the bubble
  // menu colours do, so typing carries on there. This runs synchronously, before the popup
  // unmounts: the editor's focus command waits an animation frame, and a key pressed in that
  // frame would land on <body> and be lost.
  const returnFocusToCallout = () => {
    if (editor.isDestroyed) return;
    const pos = getPos();
    if (typeof pos !== "number") return;
    const { state, view } = editor;
    const callout = state.doc.nodeAt(pos);
    if (!callout) return;
    const calloutEnd = pos + callout.nodeSize;
    const { from, to } = state.selection;
    if (from > pos && to < calloutEnd) {
      // The selection is already inside the callout: keep it.
      view.focus();
      return;
    }
    // The caret is elsewhere, or the whole callout is node-selected (typing would replace it). Put
    // it at the last text position inside the callout. Text only (`textOnly`): a node selection on a
    // trailing image, divider or embed would let the next key replace that node.
    const $end = state.doc.resolve(calloutEnd - 1);
    const caret = Selection.findFrom($end, -1, true);
    if (caret && caret.from > pos && caret.to < calloutEnd) {
      view.dispatch(state.tr.setSelection(caret));
      view.focus();
      return;
    }
    // No text in the callout to type into: leave the selection alone and keep focus on the
    // colour button rather than on <body>.
    colorTriggerRef.current?.focus();
  };

  return (
    <NodeViewWrapper
      key={node.attrs[ECalloutAttributeNames.ID]}
      className="editor-callout-component group/callout-node relative my-2 flex items-start gap-4 rounded-lg bg-layer-3 p-4 break-words text-primary transition-colors duration-500"
      style={{
        backgroundColor: activeBackgroundColor,
      }}
    >
      <CalloutBlockLogoSelector
        key={node.attrs[ECalloutAttributeNames.ID]}
        blockAttributes={node.attrs}
        disabled={!editor.isEditable}
        isOpen={isEmojiPickerOpen}
        handleOpen={(val) => setIsEmojiPickerOpen(val)}
        updateAttributes={updateAttributes}
      />
      <CalloutBlockColorSelector
        triggerRef={colorTriggerRef}
        disabled={!editor.isEditable}
        isOpen={isColorPickerOpen}
        toggleDropdown={() => setIsColorPickerOpen((prev) => !prev)}
        onSelect={(val) => {
          updateAttributes({
            [ECalloutAttributeNames.BACKGROUND]: val,
          });
          updateStoredBackgroundColor(val);
          returnFocusToCallout();
        }}
      />
      <NodeViewContent as="div" className="w-full break-words" />
    </NodeViewWrapper>
  );
}
