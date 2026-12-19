/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { FormEvent, ReactNode } from "react";
import { useEffect, useState } from "react";
import { observer } from "mobx-react";
import { Link, useLocation } from "react-router";
import { useSearchParams } from "next/navigation";
// icons
import { TickCircleOutline } from "@makeplane/propel/icons";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { useTranslation } from "@plane/i18n";
import { SitesAuthService } from "@plane/services";
// helpers
import type { EAuthenticationErrorCodes } from "@/helpers/authentication.helper";
import { authErrorHandler } from "@/helpers/authentication.helper";
import { clearEmailFromAddressBar, emailFromNavigation } from "@/helpers/password-reset";
import { checkEmailValidity } from "@/helpers/string.helper";
// hooks
import useTimer from "@/hooks/use-timer";

const authService = new SitesAuthService();

/**
 * Asks for a reset link for space. The API answers the same for every valid
 * email; the link, if one is sent, opens space's reset page.
 */
export const ForgotPasswordForm = observer(function ForgotPasswordForm() {
  const searchParams = useSearchParams();
  const { t } = useTranslation();
  const location = useLocation();
  // The sign-in form passes the email in router state, so it never enters the
  // address or history; an `email` query parameter is the fallback for a link
  // typed or shared by hand, and otherwise the field starts empty.
  const [email, setEmail] = useState(() => emailFromNavigation(location.state, searchParams.get("email")));
  // Read once above; the email then leaves the address bar and this history entry.
  useEffect(() => {
    clearEmailFromAddressBar();
  }, []);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<ReactNode>(undefined);
  const { timer: resendTimer, setTimer: setResendTimer } = useTimer(0);

  const isEmailValid = checkEmailValidity(email);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!isEmailValid || resendTimer > 0) return;
    setIsSubmitting(true);
    setErrorMessage(undefined);
    try {
      await authService.sendResetPasswordLink({ email });
      setResendTimer(30);
    } catch (error) {
      const code = (error as { error_code?: number | string } | undefined)?.error_code;
      // RATE_LIMIT_EXCEEDED, INVALID_EMAIL, SMTP_NOT_CONFIGURED…; anything else is generic.
      const errorInfo = authErrorHandler(String(code ?? "") as EAuthenticationErrorCodes);
      setErrorMessage(errorInfo?.message ?? t("auth.forgot_password.toast.error.message"));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="mt-10 flex w-full flex-grow flex-col items-center justify-center py-6">
      <div className="relative flex w-full max-w-[22.5rem] flex-col gap-6">
        {errorMessage && (
          <Banner
            placement="inline"
            variant="info"
            role="alert"
            description={errorMessage}
            dismissLabel={t("close")}
            onDismiss={() => setErrorMessage(undefined)}
          />
        )}
        <div className="flex flex-col gap-1">
          <h1 className="text-h4-semibold text-primary">{t("auth.forgot_password.title")}</h1>
          <p className="text-body-sm-regular text-tertiary">{t("auth.forgot_password.description")}</p>
        </div>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1">
            <InputField
              size="xl"
              orientation="vertical"
              label={t("auth.common.email.label")}
              error={email && !isEmailValid ? t("auth.common.email.errors.invalid") : undefined}
              id="email"
              name="email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder={t("auth.common.email.placeholder")}
              autoComplete="email"
              disabled={resendTimer > 0}
            />
            {resendTimer > 0 && (
              <p
                role="status"
                className="flex w-full items-start gap-1 px-1 text-caption-sm-medium text-success-primary"
              >
                <TickCircleOutline height={12} width={12} className="mt-0.5" />
                {t("auth.forgot_password.email_sent")}
              </p>
            )}
          </div>
          <Button
            type="submit"
            variant="primary"
            size="lg"
            stretch="full"
            label={
              resendTimer > 0
                ? t("auth.common.resend_in", { seconds: resendTimer })
                : t("auth.forgot_password.send_reset_link")
            }
            disabled={!isEmailValid || isSubmitting || resendTimer > 0}
            loading={isSubmitting}
          />
          <div className="flex justify-center">
            <AnchorButton
              variant="secondary"
              size="lg"
              render={<Link to="/" />}
              label={t("auth.common.back_to_sign_in")}
            />
          </div>
        </form>
      </div>
    </div>
  );
});
