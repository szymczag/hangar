/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
import { useHref } from "react-router";
import { useRouter } from "next/navigation";
// helpers
import { navigateToSignIn } from "@/helpers/sign-in-navigation";
// hooks
import { useFrameState } from "@/hooks/use-frame-state";

/** Goes to the sign-in page at `path`, outside the frame when the board is framed. */
export const useSignInNavigation = (path: string) => {
  const router = useRouter();
  const href = useHref(path);
  // "unknown" only lasts until hydration ends; treat it as framed so a click
  // that early can never navigate a frame to sign-in.
  const framed = useFrameState() !== "top";
  return useCallback(
    () =>
      navigateToSignIn({
        path,
        href,
        framed,
        push: router.push,
        open: (url, target, features) => window.open(url, target, features),
      }),
    [path, href, framed, router]
  );
};
