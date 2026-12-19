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
// failure (no response, 5xx, 408, 425, 429) waits before the next attempt,
// doubling each time up to the cap, and keeps retrying; after
// WARN_AFTER_FAILURES in a row the editor is told that changes are not being
// saved. A refusal that sending the same document again cannot change stops
// the automatic attempts until the connection drops again or the editor
// presses Ctrl+S, and is shown as well.
export const FALLBACK_RETRY_BASE_MS = 2_000;
export const FALLBACK_RETRY_MAX_MS = 60_000;
export const WARN_AFTER_FAILURES = 5;

// 408, 425 and 429 can succeed later; every other 4xx refuses the request itself.
const RETRYABLE_CLIENT_STATUSES = new Set([408, 425, 429]);

const FORCE_CLOSE_LIMITS: Record<string, TPageSaveLimit> = {
  document_too_large: "content_too_large",
  document_too_deep: "json_too_deep",
};

/** The API refused the save because the page was locked or archived meanwhile. */
export type TPageClosedReason = "page_locked" | "page_archived";

/** Why saving does not happen, shown to the editor: a lost session, a locked or archived page, or anything else. */
export type TPageSaveWarning = "signed_out" | "not_saving" | TPageClosedReason;

/** The banner text for each save warning (packages/i18n/src/locales/<locale>/page.json). */
export const SAVE_WARNING_MESSAGES: Record<TPageSaveWarning, string> = {
  signed_out: "page_save_signed_out_banner.message",
  not_saving: "page_save_stopped_banner.message",
  page_locked: "page_locked_save_banner.message",
  page_archived: "page_archived_save_banner.message",
};

/** The limit a server force-close named, if any. */
export const getForceCloseLimit = (state: CollaborationState | null): TPageSaveLimit | null => {
  const stage = state?.stage;
  if (stage?.kind !== "disconnected" || stage.error.type !== "forced-close") return null;
  return (stage.error.reason && FORCE_CLOSE_LIMITS[stage.error.reason]) || null;
};

/**
 * The limit banner to show: the close reason, unless a save after it succeeded,
 * or the fallback save's own refusal.
 */
export const getPageLimit = (
  state: CollaborationState | null,
  saveLimit: TPageSaveLimit | null,
  resumedAfterClose: boolean
): TPageSaveLimit | null => saveLimit ?? (resumedAfterClose ? null : getForceCloseLimit(state));

/** The server refused the document itself: sending it again on its own would be refused the same way. */
export const isClosedByServer = (state: CollaborationState | null): boolean => {
  const stage = state?.stage;
  return stage?.kind === "disconnected" && stage.error.type === "forced-close" && stage.error.permanent;
};

type TSaveFailure = {
  retryable: boolean;
  limit: TPageSaveLimit | null;
  status: number | undefined;
  // The page became locked or archived meanwhile.
  pageClosed?: TPageClosedReason;
};

// The description endpoint's refusals for a locked or archived page (apps/api/plane/utils/error_codes.py).
const PAGE_CLOSED_CODES = new Map<unknown, TPageClosedReason>([
  [4701, "page_locked"],
  ["PAGE_LOCKED", "page_locked"],
  [4702, "page_archived"],
  ["PAGE_ARCHIVED", "page_archived"],
]);

const isPageClosedReason = (value: unknown): value is TPageClosedReason =>
  value === "page_locked" || value === "page_archived";

/**
 * The live server's notice that it could not store this page because the page
 * is locked or archived (apps/live/src/extensions/database.ts), if the message
 * is one.
 */
export const getPageClosedNotice = (payload: unknown, pageId: string | undefined): TPageClosedReason | null => {
  if (typeof payload !== "string" || !pageId) return null;
  let message: unknown;
  try {
    message = JSON.parse(payload);
  } catch {
    // Legacy stateless action names are not JSON.
    return null;
  }
  const event = message as {
    action?: unknown;
    affectedPages?: { currentPage?: unknown };
    data?: { error_type?: unknown; error_code?: unknown };
  } | null;
  if (event?.action !== "error" || event.affectedPages?.currentPage !== pageId) return null;
  if (event.data?.error_type !== "store") return null;
  const code = event.data.error_code;
  return isPageClosedReason(code) ? code : null;
};

/**
 * Fork (see FORK.md row 254): the API refused a save because the page was
 * locked or archived. The page is marked so, as the realtime handler does: it
 * is read-only from then on, so nothing is sent again.
 */
const markPageClosed = (page: TPageInstance, reason: TPageClosedReason) => {
  if (reason === "page_locked" && !page.is_locked) page.mutateProperties({ is_locked: true });
  if (reason === "page_archived" && !page.archived_at) page.mutateProperties({ archived_at: new Date().toISOString() });
};

export const classifySaveFailure = (error: unknown): TSaveFailure => {
  const response = (error as { response?: { status?: unknown; data?: unknown } } | null)?.response;
  const status = typeof response?.status === "number" ? response.status : undefined;
  // No response: the request never reached the API (offline, timeout).
  if (status === undefined) return { retryable: true, limit: null, status };
  if (status === 413) return { retryable: false, limit: "content_too_large", status };
  const errorCode = (response?.data as { error_code?: unknown } | undefined)?.error_code;
  if (status === 400 && errorCode === "json_too_deep") return { retryable: false, limit: "json_too_deep", status };
  const errorMessage = (response?.data as { error_message?: unknown } | undefined)?.error_message;
  const pageClosed =
    status === 400 ? (PAGE_CLOSED_CODES.get(errorCode) ?? PAGE_CLOSED_CODES.get(errorMessage)) : undefined;
  if (pageClosed) return { retryable: false, limit: null, status, pageClosed };
  if (status >= 400 && status < 500) return { retryable: RETRYABLE_CLIENT_STATUSES.has(status), limit: null, status };
  return { retryable: true, limit: null, status };
};

const isLiveStage = (stage: CollaborationState["stage"] | null | undefined) =>
  stage?.kind === "synced" || stage?.kind === "awaiting-sync";

/** A lock or archive warning ends once the page is unlocked or restored. */
const getVisibleSaveWarning = (warning: TPageSaveWarning | null, page: TPageInstance): TPageSaveWarning | null => {
  if (warning === "page_locked") return page.is_locked ? warning : null;
  if (warning === "page_archived") return page.archived_at ? warning : null;
  return warning;
};

/**
 * Fork (see FORK.md row 254): the live server's notice that it could not store
 * the page as it is locked or archived, for users who could otherwise edit it.
 */
const usePageClosedNotice = (
  page: TPageInstance,
  latest: React.RefObject<{ page: TPageInstance }>,
  setSaveWarning: (warning: TPageSaveWarning) => void
) => {
  const realtime = page.editor?.editorRef;
  const pageId = page.id;
  useEffect(() => {
    const listener = realtime?.listenToRealTimeUpdate();
    if (!listener) return;
    const handleMessage = (message: { payload: unknown }) => {
      const reason = getPageClosedNotice(message?.payload, pageId);
      if (!reason || !latest.current.page.canCurrentUserEditPage) return;
      markPageClosed(latest.current.page, reason);
      setSaveWarning(reason);
    };
    listener.on("stateless", handleMessage);
    return () => listener.off("stateless", handleMessage);
  }, [realtime, pageId, latest, setSaveWarning]);
};

export const fallbackRetryDelay = (failures: number) =>
  Math.min(FALLBACK_RETRY_BASE_MS * 2 ** Math.max(failures - 1, 0), FALLBACK_RETRY_MAX_MS);

export const usePageFallback = (args: TArgs) => {
  const { editorRef, fetchPageDescription, collaborationState, updatePageDescription, page } = args;

  const [isFetchingFallbackBinary, setIsFetchingFallbackBinary] = useState(false);
  // Fork (see FORK.md row 251): a limit refusal is kept with the collaboration
  // stage it was seen in and ends with it (the next loss is tried again). The
  // warning lasts until a save succeeds or live sync is back, so failures
  // across several losses of the connection still reach it.
  const [savedLimit, setSavedLimit] = useState<{ value: TPageSaveLimit; stage: unknown } | null>(null);
  const [saveWarning, setSaveWarning] = useState<TPageSaveWarning | null>(null);
  const currentStage = collaborationState?.stage ?? null;
  const saveLimit = savedLimit && savedLimit.stage === currentStage ? savedLimit.value : null;
  // Live sync back clears the warning, adjusted while rendering the new stage.
  // A locked or archived page's warning stays: live sync cannot save that page either.
  const [seenStage, setSeenStage] = useState(currentStage);
  if (seenStage !== currentStage) {
    setSeenStage(currentStage);
    if (isLiveStage(currentStage)) setSaveWarning((warning) => (isPageClosedReason(warning) ? warning : null));
  }
  // After a refusing close, a successful Ctrl+S shows the editor can save the
  // page over HTTP: the autosave resumes until the API refuses it again. Kept
  // as the stage it applies to, so a reconnect or a later close ends it.
  const [resumedStage, setResumedStage] = useState<CollaborationState["stage"] | null>(null);
  const resumedAfterClose = resumedStage !== null && resumedStage === collaborationState?.stage;

  // Derive connection failure from collaboration state
  const hasConnectionFailed = collaborationState?.stage.kind === "disconnected";
  const closedByServer = isClosedByServer(collaborationState);
  // The editor's own read-only signal (role, guest, locked, archived): a page
  // the user cannot edit is never saved from here.
  const canEdit = page.isContentEditable === true;
  const canFallBack = canEdit && hasConnectionFailed && (!closedByServer || resumedAfterClose);
  // The autosave runs after a refusing close: the saving notice shows exactly then.
  const savingAfterClose = canFallBack && closedByServer;

  // The latest values, read when an attempt runs, so a re-render never starts one.
  // Updated after each commit, before the effects below read it.
  const stage = currentStage;
  const latest = useRef({
    editorRef,
    fetchPageDescription,
    updatePageDescription,
    page,
    canFallBack,
    canEdit,
    hasConnectionFailed,
    stage,
  });
  useEffect(() => {
    latest.current = {
      editorRef,
      fetchPageDescription,
      updatePageDescription,
      page,
      canFallBack,
      canEdit,
      hasConnectionFailed,
      stage,
    };
  });

  usePageClosedNotice(page, latest, setSaveWarning);

  const inFlightRef = useRef(false);
  const stoppedRef = useRef(false);
  const failuresRef = useRef(0);
  const nextAttemptAtRef = useRef(0);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hasShownFallbackWarning = useRef(false);
  // Set when a manual save resumes the autosave: that save just ran, so the
  // resume itself does not start another.
  const skipResumeAttemptRef = useRef(false);

  const clearRetry = () => {
    if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
    retryTimerRef.current = null;
  };

  // Lets the next attempt run now; the failure count stays.
  const allowAttempt = () => {
    stoppedRef.current = false;
    nextAttemptAtRef.current = 0;
  };

  // A save went through or live sync is back: the failures are over.
  const resetStop = () => {
    allowAttempt();
    failuresRef.current = 0;
  };

  /**
   * One save attempt. Automatic attempts run only while the connection is
   * lost (not after the server refused the document), and not while stopped or
   * backing off. A manual one (Ctrl+S) runs whenever the connection is down,
   * after a server limit close too: the API refuses an unchanged document the
   * same way, and a reduced one is saved.
   */
  const attemptSave = useCallback(async (options?: { manual?: boolean }) => {
    const manual = options?.manual === true;
    const {
      editorRef: ref,
      fetchPageDescription: fetchLatest,
      updatePageDescription: save,
      page: current,
    } = latest.current;
    if (inFlightRef.current) return;
    if (manual) {
      if (!latest.current.hasConnectionFailed || !latest.current.canEdit) return;
      allowAttempt();
    } else {
      if (!latest.current.canFallBack || stoppedRef.current) return;
      if (Date.now() < nextAttemptAtRef.current) return;
    }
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
      resetStop();
      setSavedLimit(null);
      setSaveWarning(null);
      if (manual && !latest.current.canFallBack) {
        skipResumeAttemptRef.current = true;
        setResumedStage(latest.current.stage);
      }
    } catch (error: unknown) {
      console.error(error);
      const failure = classifySaveFailure(error);
      failuresRef.current += 1;
      if (!failure.retryable) {
        stoppedRef.current = true;
        // A locked or archived page: marked so, and the editor is told.
        if (failure.pageClosed) {
          markPageClosed(latest.current.page, failure.pageClosed);
          setSaveWarning(failure.pageClosed);
          return;
        }
        if (failure.limit) {
          setSavedLimit({ value: failure.limit, stage: latest.current.stage });
        } else {
          setSaveWarning(failure.status === 401 ? "signed_out" : "not_saving");
        }
      } else {
        if (failuresRef.current >= WARN_AFTER_FAILURES) {
          setSaveWarning("not_saving");
        }
        const delay = fallbackRetryDelay(failuresRef.current);
        nextAttemptAtRef.current = Date.now() + delay;
        retryTimerRef.current = setTimeout(() => {
          retryTimerRef.current = null;
          // The timer is the wait; a clock change must not skip the attempt.
          nextAttemptAtRef.current = 0;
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
    resetStop();
    setSavedLimit(null);
    setSaveWarning(null);
    return clearRetry;
  }, [page.id]);

  // Any stage change ends a pending resume skip; live sync back clears the
  // stop and the failure count (their banners end with the stage above).
  useEffect(() => {
    skipResumeAttemptRef.current = false;
    if (isLiveStage(stage)) resetStop();
  }, [stage]);

  // Each loss of the connection makes one fresh attempt, even after a stop;
  // nothing when the server refused the document.
  useEffect(() => {
    if (canFallBack) {
      if (skipResumeAttemptRef.current) {
        skipResumeAttemptRef.current = false;
        return;
      }
      allowAttempt();
      void attemptSave();
    } else {
      hasShownFallbackWarning.current = false;
      clearRetry();
    }
  }, [attemptSave, canFallBack]);

  useAutoSave(attemptSave);

  return {
    isFetchingFallbackBinary,
    saveLimit,
    saveWarning: getVisibleSaveWarning(saveWarning, page),
    // The refusing close no longer applies: show the saving notice, not its limit.
    resumedAfterClose,
    isSavingAfterClose: savingAfterClose && saveLimit === null,
  };
};
