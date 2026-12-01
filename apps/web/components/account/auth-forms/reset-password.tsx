/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useMemo, useState } from "react";
import { observer } from "mobx-react";
import { useSearchParams } from "next/navigation";
// icons
import { HideOutline, ShowOutline } from "@makeplane/propel/icons";
// ui
import { Banner } from "@makeplane/propel/components/banner";
import { InputField } from "@makeplane/propel/components/input-field";
import { API_BASE_URL, E_PASSWORD_STRENGTH, PASSWORD_MIN_LENGTH } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { PasswordStrengthIndicator, usePasswordStrength } from "@plane/blocks/auth";
// helpers
import type { EAuthenticationErrorCodes, TAuthErrorInfo } from "@/helpers/authentication.helper";
import { EErrorAlertType, authErrorHandler } from "@/helpers/authentication.helper";
// hooks
import { useResetLink } from "@/hooks/use-reset-link";
// services
import { AuthService } from "@/services/auth.service";
// local imports
import { FormContainer } from "./common/container";
import { AuthFormHeader } from "./common/header";

type TResetPasswordFormValues = {
  email: string;
  password: string;
  confirm_password?: string;
};

const defaultValues: TResetPasswordFormValues = {
  email: "",
  password: "",
};

// services
const authService = new AuthService();

// Fork: one show/hide toggle for both fields, which keeps the form's own control flow small.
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
 * Sets a new password from the link the API mailed. The form posts natively to
 * the app reset endpoint, which answers with a redirect: to sign-in on
 * success, or back here with an `error_code`. Fork: the link's uid and token
 * are read once, kept in memory and only used as the path of that POST; the
 * address bar drops them straight after mount (useResetLink).
 */
export const ResetPasswordForm = observer(function ResetPasswordForm() {
  // search params
  const searchParams = useSearchParams();
  const { uidb64, token, email } = useResetLink();
  const error_code = searchParams.get("error_code");
  // states
  const [showPassword, setShowPassword] = useState({
    password: false,
    retypePassword: false,
  });
  const [resetFormData, setResetFormData] = useState<TResetPasswordFormValues>({
    ...defaultValues,
    email,
  });
  const [csrfToken, setCsrfToken] = useState<string | undefined>(undefined);
  const [isPasswordInputFocused, setIsPasswordInputFocused] = useState(false);
  const [isRetryPasswordInputFocused, setIsRetryPasswordInputFocused] = useState(false);
  const [errorInfo, setErrorInfo] = useState<TAuthErrorInfo | undefined>(undefined);
  const passwordStrength = usePasswordStrength(resetFormData.password);
  // plane hooks
  const { t } = useTranslation();

  const handleShowPassword = (key: keyof typeof showPassword) =>
    setShowPassword((prev) => ({ ...prev, [key]: !prev[key] }));

  const handleFormChange = (key: keyof TResetPasswordFormValues, value: string) =>
    setResetFormData((prev) => ({ ...prev, [key]: value }));

  useEffect(() => {
    if (csrfToken === undefined)
      authService.requestCSRFToken().then((data) => data?.csrf_token && setCsrfToken(data.csrf_token));
  }, [csrfToken]);

  // Fork: not before the CSRF token has arrived, without which the post is refused.
  const isButtonDisabled = useMemo(
    () =>
      !csrfToken ||
      !resetFormData.password ||
      passwordStrength.strength !== E_PASSWORD_STRENGTH.STRENGTH_VALID ||
      resetFormData.password !== resetFormData.confirm_password,
    [csrfToken, resetFormData, passwordStrength.strength]
  );

  useEffect(() => {
    if (error_code) {
      const errorhandler = authErrorHandler(error_code?.toString() as EAuthenticationErrorCodes);
      if (errorhandler) {
        setErrorInfo(errorhandler);
      }
    }
  }, [error_code]);

  const password = resetFormData?.password ?? "";
  const confirmPassword = resetFormData?.confirm_password ?? "";
  const renderPasswordMatchError = !isRetryPasswordInputFocused || confirmPassword.length >= password.length;

  return (
    <FormContainer>
      <AuthFormHeader title="Reset password" description="Create a new password." />

      {errorInfo?.type === EErrorAlertType.BANNER_ALERT && (
        <Banner
          placement="inline"
          variant="info"
          role="alert"
          description={errorInfo.message}
          dismissLabel={t("close")}
          onDismiss={() => setErrorInfo(undefined)}
        />
      )}
      <form
        className="space-y-4"
        method="POST"
        action={`${API_BASE_URL}/auth/reset-password/${uidb64?.toString()}/${token?.toString()}/`}
      >
        <input type="hidden" name="csrfmiddlewaretoken" value={csrfToken} />
        <InputField
          size="xl"
          orientation="vertical"
          label={t("auth.common.email.label")}
          id="email"
          name="email"
          type="email"
          value={resetFormData.email}
          placeholder={t("auth.common.email.placeholder")}
          autoComplete="off"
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
            value={resetFormData.password}
            onChange={(e) => handleFormChange("password", e.target.value)}
            placeholder={t("auth.common.password.placeholder")}
            minLength={PASSWORD_MIN_LENGTH}
            onFocus={() => setIsPasswordInputFocused(true)}
            onBlur={() => setIsPasswordInputFocused(false)}
            autoComplete="new-password"
            endIcon={
              <PasswordVisibilityToggle
                isVisible={showPassword.password}
                onToggle={() => handleShowPassword("password")}
              />
            }
          />
          <div id="reset-password-support">
            <PasswordStrengthIndicator
              password={resetFormData.password}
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
          name="confirm_password"
          id="confirm_password"
          value={resetFormData.confirm_password}
          onChange={(e) => handleFormChange("confirm_password", e.target.value)}
          placeholder={t("auth.common.password.confirm_password.placeholder")}
          onFocus={() => setIsRetryPasswordInputFocused(true)}
          onBlur={() => setIsRetryPasswordInputFocused(false)}
          autoComplete="new-password"
          endIcon={
            <PasswordVisibilityToggle
              isVisible={showPassword.retypePassword}
              onToggle={() => handleShowPassword("retypePassword")}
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
          disabled={isButtonDisabled}
        />
      </form>
    </FormContainer>
  );
});
