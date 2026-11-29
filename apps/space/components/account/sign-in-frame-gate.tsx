/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { useLocation } from "react-router";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
// hooks
import type { FrameState } from "@/hooks/use-frame-state";
import { useSignInNavigation } from "@/hooks/use-sign-in-navigation";

/**
 * Renders the sign-in forms only in a top-level page. In a frame, which is
 * reachable from a board another site embeds through client-side navigation
 * (frame-ancestors only applies to document loads), no credential input is
 * rendered: only an action that opens sign-in outside the frame. Until the
 * frame state is known (server render and hydration) nothing is rendered.
 */
export function SignInFrameGate({ frameState, children }: { frameState: FrameState; children: ReactNode }) {
  if (frameState === "top") return <>{children}</>;
  if (frameState === "framed") return <FramedSignIn />;
  return null;
}

function FramedSignIn() {
  const { t } = useTranslation();
  const { pathname, search } = useLocation();
  const openSignIn = useSignInNavigation(`${pathname}${search}`);
  return (
    <div className="mt-10 flex w-full flex-grow flex-col items-center justify-center py-6">
      <div className="flex w-full max-w-[22.5rem] flex-col items-center gap-4 text-center">
        <h1 className="text-h4-semibold text-primary">{t("auth.sign_in.framed.title")}</h1>
        <p className="text-body-sm-regular text-secondary">{t("auth.sign_in.framed.description")}</p>
        <Button
          variant="primary"
          size="lg"
          stretch="auto"
          onClick={openSignIn}
          label={t("auth.sign_in.framed.action")}
        />
      </div>
    </div>
  );
}
