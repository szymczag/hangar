/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
import { useTranslation } from "@plane/i18n";
import { setToast } from "./toast-manager";

/** The toast shown once the text is on the clipboard. */
export type CopyToastContent = {
  type?: "success" | "info";
  title: string;
  message?: string;
};

/** The error toast shown when the copy failed. */
export type CopyErrorToastContent = {
  title: string;
  message?: string;
};

export type CopyWithToast = (
  copy: () => Promise<void>,
  success: CopyToastContent,
  error?: CopyErrorToastContent
) => Promise<boolean>;

/**
 * Runs a clipboard copy (`copyTextToClipboard`, `copyUrlToClipboard` from @plane/utils) and reports
 * the outcome: the success toast only once the copy resolved, the error toast when it rejected.
 * It never rejects, so a caller can `void` it, and resolves to whether the copy succeeded.
 */
export const copyWithToast = async (
  copy: () => Promise<void>,
  success: CopyToastContent,
  error: CopyErrorToastContent
): Promise<boolean> => {
  try {
    await copy();
  } catch {
    setToast({ type: "error", title: error.title, message: error.message });
    return false;
  }
  setToast({ type: success.type ?? "success", title: success.title, message: success.message });
  return true;
};

/**
 * `copyWithToast` with the shared, translated error toast (`common.clipboard_copy_failed`) unless the
 * caller names its own. Every copy in the apps goes through this, so a failed copy (an insecure
 * context whose execCommand fallback is refused, a denied permission) is never silent and never
 * reported as copied.
 */
export const useCopyWithToast = (): CopyWithToast => {
  const { t } = useTranslation();
  return useCallback<CopyWithToast>(
    (copy, success, error) => copyWithToast(copy, success, error ?? { title: t("common.clipboard_copy_failed") }),
    [t]
  );
};
