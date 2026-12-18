/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect } from "react";
import { observer } from "mobx-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useLocation } from "react-router";
import { Controller, useForm } from "react-hook-form";
// icons
import { TickCircleOutline } from "@makeplane/propel/icons";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { InputField } from "@makeplane/propel/components/input-field";
import { setToast } from "@plane/blocks/toast";

import { checkEmailValidity } from "@plane/utils";
// hooks
import { clearEmailFromAddressBar, emailFromNavigation } from "@/helpers/password-reset";
import useTimer from "@/hooks/use-timer";
// services
import { AuthService } from "@/services/auth.service";
// local components
import { FormContainer } from "./common/container";
import { AuthFormHeader } from "./common/header";

type TForgotPasswordFormValues = {
  email: string;
};

const defaultValues: TForgotPasswordFormValues = {
  email: "",
};

// services
const authService = new AuthService();

export const ForgotPasswordForm = observer(function ForgotPasswordForm() {
  // search params
  const searchParams = useSearchParams();
  const location = useLocation();
  // The sign-in form passes the email in router state, so it never enters the address or history;
  // an `email` query parameter is the fallback for a link typed or shared by hand.
  const email = emailFromNavigation(location.state, searchParams.get("email"));
  // The field is prefilled on mount; the email then leaves the address bar and this history entry.
  useEffect(() => {
    clearEmailFromAddressBar();
  }, []);
  // plane hooks
  const { t } = useTranslation();
  // timer
  const { timer: resendTimerCode, setTimer: setResendCodeTimer } = useTimer(0);

  // form info
  const {
    control,
    formState: { errors, isSubmitting, isValid },
    handleSubmit,
  } = useForm<TForgotPasswordFormValues>({
    defaultValues: {
      ...defaultValues,
      email,
    },
  });

  const handleForgotPassword = async (formData: TForgotPasswordFormValues) => {
    await authService
      .sendResetPasswordLink({
        email: formData.email,
      })
      .then(() => {
        setToast({
          type: "success",
          title: t("auth.forgot_password.toast.success.title"),
          message: t("auth.forgot_password.toast.success.message"),
        });
        setResendCodeTimer(30);
        return undefined;
      })
      .catch((err) => {
        setToast({
          type: "error",
          title: t("auth.forgot_password.toast.error.title"),
          message: err?.error ?? t("auth.forgot_password.toast.error.message"),
        });
      });
  };

  return (
    <FormContainer>
      <AuthFormHeader title="Reset password" description="Regain access to your account." />
      <form onSubmit={handleSubmit(handleForgotPassword)} className="space-y-4">
        <div className="space-y-1">
          <Controller
            control={control}
            name="email"
            rules={{
              required: t("auth.common.email.errors.required"),
              validate: (value) => checkEmailValidity(value) || t("auth.common.email.errors.invalid"),
            }}
            render={({ field: { value, onChange, ref } }) => (
              <InputField
                size="xl"
                orientation="vertical"
                label={t("auth.common.email.label")}
                error={errors.email?.message}
                id="email"
                name="email"
                type="email"
                value={value}
                onChange={onChange}
                ref={ref}
                placeholder={t("auth.common.email.placeholder")}
                autoComplete="off"
                disabled={resendTimerCode > 0}
              />
            )}
          />
          {resendTimerCode > 0 && (
            <p className="flex w-full items-start gap-1 px-1 text-caption-sm-medium text-success-primary">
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
            resendTimerCode > 0
              ? t("auth.common.resend_in", { seconds: resendTimerCode })
              : t("auth.forgot_password.send_reset_link")
          }
          disabled={!isValid}
          loading={isSubmitting || resendTimerCode > 0}
        />
        <div className="flex justify-center">
          <AnchorButton
            variant="primary"
            size="lg"
            render={<Link href="/" />}
            label={t("auth.common.back_to_sign_in")}
          />
        </div>
      </form>
    </FormContainer>
  );
});
