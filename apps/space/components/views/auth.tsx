/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// components
import { AuthRoot } from "@/components/account/auth-forms";
import { SignInFrameGate } from "@/components/account/sign-in-frame-gate";
import { PoweredBy } from "@/components/common/powered-by";
// hooks
import { useFrameState } from "@/hooks/use-frame-state";
// local imports
import { AuthHeader } from "./header";

export function AuthView() {
  const frameState = useFrameState();
  return (
    <div className="relative z-10 flex h-screen w-screen flex-col items-center overflow-hidden overflow-y-auto bg-surface-1 px-8 pt-6 pb-10">
      <AuthHeader />
      <SignInFrameGate frameState={frameState}>
        <AuthRoot />
      </SignInFrameGate>
      <PoweredBy />
    </div>
  );
}
