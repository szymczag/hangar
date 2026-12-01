/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// components
import { ResetPasswordForm } from "@/components/account/auth-forms/reset-password";
import { PasswordResetView } from "@/components/views/password-reset";

// The page a space reset link opens (AUTH_ROUTE_PATHS.resetPassword). It is
// served with Referrer-Policy: no-referrer (entry.server.tsx) and is framed by
// this origin only, like the sign-in page.
export const meta = () => [{ title: "Reset password - Hangar" }];

function ResetPasswordPage() {
  return (
    <PasswordResetView>
      <ResetPasswordForm />
    </PasswordResetView>
  );
}

export default ResetPasswordPage;
