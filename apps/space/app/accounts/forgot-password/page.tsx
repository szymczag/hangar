/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// components
import { ForgotPasswordForm } from "@/components/account/auth-forms/forgot-password";
import { PasswordResetView } from "@/components/views/password-reset";

export const meta = () => [{ title: "Forgot password - Hangar" }];

function ForgotPasswordPage() {
  return (
    <PasswordResetView>
      <ForgotPasswordForm />
    </PasswordResetView>
  );
}

export default ForgotPasswordPage;
