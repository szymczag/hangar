/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
// components
import { SignInFrameGate } from "@/components/account/sign-in-frame-gate";
import { PoweredBy } from "@/components/common/powered-by";
// hooks
import { useFrameState } from "@/hooks/use-frame-state";
// local imports
import { AuthHeader } from "./header";

/**
 * The frame of the forgot-password and reset-password pages: the sign-in
 * page's header and footer, and the same gate, so neither form renders inside
 * a frame or before the frame state is known.
 */
export function PasswordResetView({ children }: { children: ReactNode }) {
  const frameState = useFrameState();
  return (
    <div className="relative z-10 flex h-screen w-screen flex-col items-center overflow-hidden overflow-y-auto bg-surface-1 px-8 pt-6 pb-10">
      <AuthHeader />
      <SignInFrameGate frameState={frameState}>{children}</SignInFrameGate>
      <PoweredBy />
    </div>
  );
}
