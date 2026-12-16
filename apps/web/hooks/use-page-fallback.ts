/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { EditorRefApi, CollaborationState } from "@plane/editor";
// plane editor
import { convertBinaryDataToBase64String, getBinaryDataFromDocumentEditorHTMLString } from "@plane/editor/lib";
// plane types
import type { TDocumentPayload } from "@plane/types";
// hooks
import useAutoSave from "@/hooks/use-auto-save";
import type { TPageInstance } from "@/store/pages/base-page";

type TArgs = {
  editorRef: React.RefObject<EditorRefApi | null>;
  fetchPageDescription: () => Promise<ArrayBuffer>;
  collaborationState: CollaborationState | null;
  updatePageDescription: (data: TDocumentPayload) => Promise<void>;
  page: TPageInstance;
};

/** Why the page cannot be saved as it is; shown to the editor, the local content stays. */
export type TPageSaveLimit = "content_too_large" | "json_too_deep";

// Fork (see FORK.md row 251): the fallback save runs once when the live
// connection is lost, then on the autosave interval or Ctrl+S. A transient
// failure waits before the next attempt, doubling each time up to the cap,
// and stops after MAX_TRANSIENT_FAILURES in a row. A refusal that sending the
// same document again cannot change stops it for good.
export const FALLBACK_RETRY_BASE_MS = 2_000;
export const FALLBACK_RETRY_MAX_MS = 60_000;
export const MAX_TRANSIENT_FAILURES = 5;

// 408, 425 and 429 can succeed later; every other 4xx refuses the request itself.
const RETRYABLE_CLIENT_STATUSES = new Set([408, 425, 429]);

const FORCE_CLOSE_LIMITS: Record<string, TPageSaveLimit> = {
  document_too_large: "content_too_large",
  document_too_deep: "json_too_deep",
};

/** The limit a server force-close named, if any. */
export const getForceCloseLimit = (state: CollaborationState | null): TPageSaveLimit | null => {
  const stage = state?.stage;
  if (stage?.kind !== "disconnected" || stage.error.type !== "forced-close") return null;
  return (stage.error.reason && FORCE_CLOSE_LIMITS[stage.error.reason]) || null;
};

/** The server closed the document for good: re-sending it would be refused the same way. */
export const isClosedByServer = (state: CollaborationState | null): boolean => {
  const stage = state?.stage;
  return stage?.kind === "disconnected" && stage.error.type === "forced-close" && stage.error.permanent;
};

type TSaveFailure = { retryable: boolean; limit: TPageSaveLimit | null };

export const classifySaveFailure = (error: unknown): TSaveFailure => {
  const response = (error as { response?: { status?: unknown; data?: unknown } } | null)?.response;
  const status = typeof response?.status === "number" ? response.status : undefined;
  // No response: the request never reached the API (offline, timeout).
  if (status === undefined) return { retryable: true, limit: null };
  if (status === 413) return { retryable: false, limit: "content_too_large" };
  const errorCode = (response?.data as { error_code?: unknown } | undefined)?.error_code;
  if (status === 400 && errorCode === "json_too_deep") return { retryable: false, limit: "json_too_deep" };
  if (status >= 400 && status < 500) return { retryable: RETRYABLE_CLIENT_STATUSES.has(status), limit: null };
  return { retryable: true, limit: null };
};

export const fallbackRetryDelay = (failures: number) =>
  Math.min(FALLBACK_RETRY_BASE_MS * 2 ** Math.max(failures - 1, 0), FALLBACK_RETRY_MAX_MS);

export const usePageFallback = (args: TArgs) => {
  const { editorRef, fetchPageDescription, collaborationState, updatePageDescription, page } = args;

  const [isFetchingFallbackBinary, setIsFetchingFallbackBinary] = useState(false);
  const [saveLimit, setSaveLimit] = useState<TPageSaveLimit | null>(null);

  // Derive connection failure from collaboration state
  const hasConnectionFailed = collaborationState?.stage.kind === "disconnected";
  const closedByServer = isClosedByServer(collaborationState);
  const canFallBack = hasConnectionFailed && !closedByServer;

  // The latest values, read when an attempt runs, so a re-render never starts one.
  // Updated after each commit, before the effects below read it.
  const latest = useRef({ editorRef, fetchPageDescription, updatePageDescription, page, canFallBack });
  useEffect(() => {
    latest.current = { editorRef, fetchPageDescription, updatePageDescription, page, canFallBack };
  });

  const inFlightRef = useRef(false);
  const stoppedRef = useRef(false);
  const failuresRef = useRef(0);
  const nextAttemptAtRef = useRef(0);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hasShownFallbackWarning = useRef(false);

  const clearRetry = () => {
    if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
    retryTimerRef.current = null;
  };

  const attemptSave = useCallback(async () => {
    const {
      editorRef: ref,
      fetchPageDescription: fetchLatest,
      updatePageDescription: save,
      page: current,
    } = latest.current;
    if (!latest.current.canFallBack || stoppedRef.current || inFlightRef.current) return;
    if (Date.now() < nextAttemptAtRef.current) return;
    const editor = ref.current;
    if (!editor) return;

    if (!hasShownFallbackWarning.current) {
      console.warn("Websocket Connection lost, your changes are being saved using backup mechanism.");
      hasShownFallbackWarning.current = true;
    }

    inFlightRef.current = true;
    clearRetry();
    try {
      setIsFetchingFallbackBinary(true);

      const latestEncodedDescription = await fetchLatest();
      let latestDecodedDescription: Uint8Array;
      if (latestEncodedDescription && latestEncodedDescription.byteLength > 0) {
        latestDecodedDescription = new Uint8Array(latestEncodedDescription);
      } else {
        latestDecodedDescription = getBinaryDataFromDocumentEditorHTMLString(
          current.description_html ?? "<p></p>",
          current.name
        );
      }

      // Merges the stored document into the local one; local edits stay.
      editor.setProviderDocument(latestDecodedDescription);
      const { binary, html, json } = editor.getDocument();
      if (!binary || !json) return;
      const encodedBinary = convertBinaryDataToBase64String(binary);

      await save({
        description_binary: encodedBinary,
        description_html: html,
        description_json: json,
      });
      failuresRef.current = 0;
      nextAttemptAtRef.current = 0;
    } catch (error: unknown) {
      console.error(error);
      const failure = classifySaveFailure(error);
      if (failure.limit) setSaveLimit(failure.limit);
      failuresRef.current += 1;
      if (!failure.retryable || failuresRef.current >= MAX_TRANSIENT_FAILURES) {
        stoppedRef.current = true;
      } else {
        const delay = fallbackRetryDelay(failuresRef.current);
        nextAttemptAtRef.current = Date.now() + delay;
        retryTimerRef.current = setTimeout(() => {
          retryTimerRef.current = null;
          void attemptSave();
        }, delay);
      }
    } finally {
      inFlightRef.current = false;
      setIsFetchingFallbackBinary(false);
    }
  }, []);

  // A new page starts with a clean slate; leaving one cancels its pending retry.
  useEffect(() => {
    stoppedRef.current = false;
    failuresRef.current = 0;
    nextAttemptAtRef.current = 0;
    setSaveLimit(null);
    return clearRetry;
  }, [page.id]);

  // One attempt when the connection is lost; nothing when the server closed the document.
  useEffect(() => {
    if (canFallBack) {
      void attemptSave();
    } else {
      hasShownFallbackWarning.current = false;
      clearRetry();
    }
  }, [attemptSave, canFallBack]);

  useAutoSave(attemptSave);

  return { isFetchingFallbackBinary, saveLimit };
};
