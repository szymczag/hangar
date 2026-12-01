/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
// helpers
import { clearResetLinkFromAddressBar } from "@/helpers/password-reset";

export type TResetLink = { uidb64: string | null; token: string | null; email: string };

/**
 * The reset link's uid, token and email, read once from the address on the
 * first render and kept in memory. Straight after mount, before any user
 * action, the uid and token are removed from the address bar and the history
 * entry; the email stays.
 */
export const useResetLink = (): TResetLink => {
  const searchParams = useSearchParams();
  const [link] = useState<TResetLink>(() => ({
    uidb64: searchParams.get("uidb64"),
    token: searchParams.get("token"),
    email: searchParams.get("email") ?? "",
  }));

  useEffect(() => {
    clearResetLinkFromAddressBar();
  }, []);

  return link;
};
