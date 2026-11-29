/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { NodeViewWrapper, NodeViewContent } from "@tiptap/react";
import ts from "highlight.js/lib/languages/typescript";
import { common, createLowlight } from "lowlight";
import { CloseOutline, CopyOutline, TickOutline } from "@makeplane/propel/icons";
import { useEffect, useRef, useState } from "react";
// ui
import { IconButton } from "@makeplane/propel/components/icon-button";
import { copyTextToClipboard } from "@plane/utils";
// types
import type { TCodeBlockAttributes } from "./types";
import { ECodeBlockAttributeNames } from "./types";

// we just have ts support for now
const lowlight = createLowlight(common);
lowlight.register("ts", ts);

type Props = {
  node: ProseMirrorNode;
};

type TCopyState = "idle" | "copied" | "failed";

const COPY_STATE_RESET_MS = 1000;

const COPY_LABELS: Record<TCopyState, string> = {
  idle: "Copy code",
  copied: "Copied code",
  failed: "Copy failed",
};

function CopyStateIcon({ state }: { state: TCopyState }) {
  if (state === "copied") return <TickOutline className="text-success-primary" />;
  if (state === "failed") return <CloseOutline className="text-danger-primary" />;
  return <CopyOutline />;
}

export function CodeBlockComponent({ node }: Props) {
  const [copyState, setCopyState] = useState<TCopyState>("idle");
  const resetTimeoutRef = useRef<number | null>(null);
  // derived values
  const attrs = node.attrs as TCodeBlockAttributes;

  useEffect(
    () => () => {
      if (resetTimeoutRef.current !== null) window.clearTimeout(resetTimeoutRef.current);
    },
    []
  );

  const showCopyState = (state: TCopyState) => {
    if (resetTimeoutRef.current !== null) window.clearTimeout(resetTimeoutRef.current);
    setCopyState(state);
    resetTimeoutRef.current = window.setTimeout(() => {
      resetTimeoutRef.current = null;
      setCopyState("idle");
    }, COPY_STATE_RESET_MS);
  };

  // copyTextToClipboard falls back to execCommand outside a secure context (plain http), where
  // navigator.clipboard is undefined, and puts focus and the caret back where they were.
  const copyToClipboard = async (e: React.MouseEvent<HTMLButtonElement, MouseEvent>) => {
    e.preventDefault();
    e.stopPropagation();
    try {
      await copyTextToClipboard(node.textContent);
      showCopyState("copied");
    } catch {
      showCopyState("failed");
    }
  };

  return (
    <NodeViewWrapper key={attrs[ECodeBlockAttributeNames.ID]} className="code-block group/code relative">
      <div className="pointer-events-none absolute top-2 right-2 z-10 opacity-0 transition-opacity group-focus-within/code:pointer-events-auto group-focus-within/code:opacity-100 group-hover/code:pointer-events-auto group-hover/code:opacity-100">
        <IconButton
          aria-label={COPY_LABELS[copyState]}
          variant="secondary"
          size="lg"
          icon={<CopyStateIcon state={copyState} />}
          onClick={(e) => void copyToClipboard(e)}
        />
      </div>

      <pre className="my-2 rounded-lg bg-layer-3 p-4 text-primary">
        <NodeViewContent<"code"> as="code" className="whitespace-pre-wrap" />
      </pre>
    </NodeViewWrapper>
  );
}
