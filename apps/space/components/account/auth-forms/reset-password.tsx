/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useMemo, useState } from "react";
import { observer } from "mobx-react";
import { Link } from "react-router";
import { useSearchParams } from "next/navigation";
// icons
import { HideOutline, ShowOutline } from "@makeplane/propel/icons";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { PasswordStrengthIndicator, usePasswordStrength } from "@plane/blocks/auth";
import { API_BASE_URL, E_PASSWORD_STRENGTH, PASSWORD_MIN_LENGTH } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { AuthService } from "@plane/services";
// helpers
import type { TAuthErrorInfo } from "@/helpers/authentication.helper";
import { EAuthenticationErrorCodes, EErrorAlertType, authErrorHandler } from "@/helpers/authentication.helper";
import { clearResetLinkFromAddressBar, resetPasswordAction } from "@/helpers/password-reset";
// local imports
import { AuthBanner } from "./auth-banner";

const authService = new AuthService();

function PasswordVisibilityToggle({ isVisible, onToggle }: { isVisible: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      onClick={onToggle}
      className="grid size-5 shrink-0 place-items-center"
      aria-label={t(isVisible ? "aria_labels.auth_forms.hide_password" : "aria_labels.auth_forms.show_password")}
    >
      {isVisible ? (
        <HideOutline className="size-5 text-placeholder" />
      ) : (
        <ShowOutline className="size-5 text-placeholder" />
      )}
    </button>
  );
}

/**
 * Sets a new password from the link the API mailed to a space user. The form
 * posts natively to the space reset endpoint, which answers with a redirect:
 * to space's sign-in on success, or back here with an `error_code`. The link's
 * uid and token are read once and only used as the path of that POST; the
 * address bar drops them as the form is sent.
 */
export const ResetPasswordForm = observer(function ResetPasswordForm() {
  // search params
  const searchParams = useSearchParams();
  const errorCode = searchParams.get("error_code");
  // The link is read on the first render only: the address is cleared on submit.
  const [action] = useState(() =>
    resetPasswordAction(API_BASE_URL, searchParams.get("uidb64"), searchParams.get("token"))
  );
  const [email] = useState(() => searchParams.get("email") ?? "");
  // states
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState({ password: false, retypePassword: false });
  const [csrfToken, setCsrfToken] = useState<string | undefined>(undefined);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isPasswordInputFocused, setIsPasswordInputFocused] = useState(false);
  const [isRetryPasswordInputFocused, setIsRetryPasswordInputFocused] = useState(false);
  const [isBannerDismissed, setIsBannerDismissed] = useState(false);
  const passwordStrength = usePasswordStrength(password);
  // plane hooks
  const { t } = useTranslation();

  useEffect(() => {
    if (!action || csrfToken !== undefined) return;
    authService
      .requestCSRFToken()
      .then((data) => data?.csrf_token && setCsrfToken(data.csrf_token))
      .catch(() => setCsrfToken(undefined));
  }, [action, csrfToken]);

  // An answer from the reset endpoint, or a page opened without a usable link.
  const bannerCode = errorCode ?? (action ? undefined : EAuthenticationErrorCodes.INVALID_PASSWORD_TOKEN);
  const errorInfo: TAuthErrorInfo | undefined =
    bannerCode && !isBannerDismissed ? authErrorHandler(bannerCode as EAuthenticationErrorCodes) : undefined;

  const isButtonDisabled = useMemo(
    () =>
      !action ||
      !csrfToken ||
      isSubmitting ||
      !password ||
      passwordStrength.strength !== E_PASSWORD_STRENGTH.STRENGTH_VALID ||
      password !== confirmPassword,
    [action, csrfToken, isSubmitting, password, passwordStrength.strength, confirmPassword]
  );

  const renderPasswordMatchError = !isRetryPasswordInputFocused || confirmPassword.length >= password.length;

  return (
    <div className="mt-10 flex w-full flex-grow flex-col items-center justify-center py-6">
      <div className="relative flex w-full max-w-[22.5rem] flex-col gap-6">
        {errorInfo?.type === EErrorAlertType.BANNER_ALERT && (
          <AuthBanner bannerData={errorInfo} handleBannerData={() => setIsBannerDismissed(true)} />
        )}
        <div className="flex flex-col gap-1">
          <h1 className="text-h4-semibold text-primary">{t("auth.reset_password.title")}</h1>
          <p className="text-body-sm-regular text-tertiary">{t("auth.reset_password.description")}</p>
        </div>
        {action ? (
          <form
            className="space-y-4"
            method="POST"
            action={action}
            onSubmit={(event) => {
              if (isButtonDisabled) {
                event.preventDefault();
                return;
              }
              setIsSubmitting(true);
              clearResetLinkFromAddressBar();
            }}
          >
            <input type="hidden" name="csrfmiddlewaretoken" value={csrfToken ?? ""} />
            <InputField
              size="xl"
              orientation="vertical"
              label={t("auth.common.email.label")}
              id="email"
              type="email"
              value={email}
              placeholder={t("auth.common.email.placeholder")}
              autoComplete="username"
              readOnly
              disabled
            />
            <div className="space-y-1">
              <InputField
                size="xl"
                orientation="vertical"
                label={t("auth.common.password.label")}
                type={showPassword.password ? "text" : "password"}
                name="password"
                id="password"
                aria-describedby="reset-password-support"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={t("auth.common.password.placeholder")}
                minLength={PASSWORD_MIN_LENGTH}
                onFocus={() => setIsPasswordInputFocused(true)}
                onBlur={() => setIsPasswordInputFocused(false)}
                autoComplete="new-password"
                endIcon={
                  <PasswordVisibilityToggle
                    isVisible={showPassword.password}
                    onToggle={() => setShowPassword((prev) => ({ ...prev, password: !prev.password }))}
                  />
                }
              />
              <div id="reset-password-support">
                <PasswordStrengthIndicator
                  password={password}
                  strengthResult={passwordStrength}
                  isFocused={isPasswordInputFocused}
                />
              </div>
            </div>
            <InputField
              size="xl"
              orientation="vertical"
              label={t("auth.common.password.confirm_password.label")}
              type={showPassword.retypePassword ? "text" : "password"}
              id="confirm_password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder={t("auth.common.password.confirm_password.placeholder")}
              onFocus={() => setIsRetryPasswordInputFocused(true)}
              onBlur={() => setIsRetryPasswordInputFocused(false)}
              autoComplete="new-password"
              endIcon={
                <PasswordVisibilityToggle
                  isVisible={showPassword.retypePassword}
                  onToggle={() => setShowPassword((prev) => ({ ...prev, retypePassword: !prev.retypePassword }))}
                />
              }
              error={
                !!confirmPassword && password !== confirmPassword && renderPasswordMatchError
                  ? t("auth.common.password.errors.match")
                  : undefined
              }
            />
            <Button
              type="submit"
              variant="primary"
              size="lg"
              stretch="full"
              label={t("auth.common.password.submit")}
              loading={isSubmitting}
              disabled={isButtonDisabled}
            />
          </form>
        ) : (
          <AnchorButton
            variant="primary"
            size="lg"
            render={<Link to="/accounts/forgot-password" />}
            label={t("auth.forgot_password.send_reset_link")}
          />
        )}
        <div className="flex justify-center">
          <AnchorButton
            variant="secondary"
            size="lg"
            render={<Link to="/" />}
            label={t("auth.common.back_to_sign_in")}
          />
        </div>
      </div>
    </div>
  );
});
