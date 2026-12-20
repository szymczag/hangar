/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import Link from "next/link";
// plane packages
import type { TAdminAuthErrorInfo } from "@plane/constants";
import { SUPPORT_EMAIL, EAdminAuthErrorCodes } from "@plane/constants";

export enum EErrorAlertType {
  BANNER_ALERT = "BANNER_ALERT",
  INLINE_FIRST_NAME = "INLINE_FIRST_NAME",
  INLINE_EMAIL = "INLINE_EMAIL",
  INLINE_PASSWORD = "INLINE_PASSWORD",
  INLINE_EMAIL_CODE = "INLINE_EMAIL_CODE",
}

// Fork (see FORK.md): the disabled-key message prints a shell command for the
// operator to paste. The address comes from the sign-in redirect, so a crafted
// link could put anything there; only a plain address with no shell
// metacharacters is spliced in, and anything else keeps the placeholder.
const RESET_COMMAND_EMAIL = /^[A-Za-z0-9_%+][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/;

export const resetCommandEmail = (email?: string): string =>
  email && email.length <= 254 && RESET_COMMAND_EMAIL.test(email) ? email : "<your email>";

// Fork (see FORK.md): second-factor titles say something the message does not
// repeat, so the banner shows them; upstream messages restate their title.
const SECOND_FACTOR_CODES = [
  EAdminAuthErrorCodes.ADMIN_2FA_REQUIRED,
  EAdminAuthErrorCodes.ADMIN_2FA_SESSION_EXPIRED,
  EAdminAuthErrorCodes.ADMIN_2FA_VERIFICATION_FAILED,
  EAdminAuthErrorCodes.ADMIN_2FA_ENROLLMENT_REQUIRED,
  EAdminAuthErrorCodes.ADMIN_2FA_NOT_CONFIGURED,
  EAdminAuthErrorCodes.ADMIN_2FA_ATTEMPTS_EXHAUSTED,
  EAdminAuthErrorCodes.ADMIN_2FA_LAST_CREDENTIAL,
  EAdminAuthErrorCodes.ADMIN_2FA_CREDENTIAL_DISABLED,
];

export const showsBannerTitle = (errorCode: EAdminAuthErrorCodes): boolean => SECOND_FACTOR_CODES.includes(errorCode);

// Fork (see FORK.md): a second-factor banner is an error, styled like the ones
// the 2FA pages show. A refusal that locks the console or cannot be retried as
// is reads as danger; one that only asks for the next step reads as a warning.
// Upstream's admin codes keep the info style they always had.
export type TAuthBannerVariant = "info" | "warning" | "danger";

const SECOND_FACTOR_DANGER_CODES = new Set([
  EAdminAuthErrorCodes.ADMIN_2FA_VERIFICATION_FAILED,
  EAdminAuthErrorCodes.ADMIN_2FA_NOT_CONFIGURED,
  EAdminAuthErrorCodes.ADMIN_2FA_ATTEMPTS_EXHAUSTED,
  EAdminAuthErrorCodes.ADMIN_2FA_CREDENTIAL_DISABLED,
]);

export const authBannerVariant = (errorCode: EAdminAuthErrorCodes): TAuthBannerVariant => {
  if (SECOND_FACTOR_DANGER_CODES.has(errorCode)) return "danger";
  if (SECOND_FACTOR_CODES.includes(errorCode)) return "warning";
  return "info";
};

const errorCodeMessages: {
  [key in EAdminAuthErrorCodes]: { title: string; message: (email?: string) => React.ReactNode };
} = {
  // admin
  [EAdminAuthErrorCodes.ADMIN_ALREADY_EXIST]: {
    title: `Admin already exists`,
    message: () => `Admin already exists. Please try again.`,
  },
  [EAdminAuthErrorCodes.REQUIRED_ADMIN_EMAIL_PASSWORD_FIRST_NAME]: {
    title: `Email, password and first name required`,
    message: () => `Email, password and first name required. Please try again.`,
  },
  [EAdminAuthErrorCodes.INVALID_ADMIN_EMAIL]: {
    title: `Invalid admin email`,
    message: () => `Invalid admin email. Please try again.`,
  },
  [EAdminAuthErrorCodes.INVALID_ADMIN_PASSWORD]: {
    title: `Invalid admin password`,
    message: () => `Invalid admin password. Please try again.`,
  },
  [EAdminAuthErrorCodes.REQUIRED_ADMIN_EMAIL_PASSWORD]: {
    title: `Email and password required`,
    message: () => `Email and password required. Please try again.`,
  },
  [EAdminAuthErrorCodes.ADMIN_AUTHENTICATION_FAILED]: {
    title: `Authentication failed`,
    message: () => `Authentication failed. Please try again.`,
  },
  [EAdminAuthErrorCodes.ADMIN_USER_ALREADY_EXIST]: {
    title: `Admin user already exists`,
    message: () => (
      <div>
        Admin user already exists.&nbsp;
        <Link className="font-medium underline underline-offset-4 transition-all hover:font-bold" href={`/admin`}>
          Sign In
        </Link>
        &nbsp;now.
      </div>
    ),
  },
  [EAdminAuthErrorCodes.ADMIN_USER_DOES_NOT_EXIST]: {
    title: `Admin user does not exist`,
    message: () => (
      <div>
        Admin user does not exist.&nbsp;
        <Link className="font-medium underline underline-offset-4 transition-all hover:font-bold" href={`/admin`}>
          Sign In
        </Link>
        &nbsp;now.
      </div>
    ),
  },
  [EAdminAuthErrorCodes.ADMIN_USER_DEACTIVATED]: {
    title: `User account deactivated`,
    message: () => `User account deactivated. Please contact ${SUPPORT_EMAIL ? SUPPORT_EMAIL : "administrator"}.`,
  },
  // Fork (see FORK.md): shared codes the instance setup also redirects with.
  [EAdminAuthErrorCodes.INSTANCE_NOT_CONFIGURED]: {
    title: `Instance not configured`,
    message: () => `The instance is not configured yet. Please try again.`,
  },
  [EAdminAuthErrorCodes.PASSWORD_TOO_WEAK]: {
    title: `Password too weak`,
    message: () => `This password is too weak. Choose a stronger one.`,
  },
  // Fork (see FORK.md): WebAuthn second factor for the console.
  [EAdminAuthErrorCodes.ADMIN_2FA_REQUIRED]: {
    title: `Security key required`,
    message: () => `This console requires a security key. Sign in again to register or use one.`,
  },
  [EAdminAuthErrorCodes.ADMIN_2FA_SESSION_EXPIRED]: {
    title: `Sign-in expired`,
    message: () => `Your sign-in took too long. Enter your password again.`,
  },
  [EAdminAuthErrorCodes.ADMIN_2FA_VERIFICATION_FAILED]: {
    title: `Security key not accepted`,
    message: () => `That security key could not be verified. Try again, or use a different key.`,
  },
  [EAdminAuthErrorCodes.ADMIN_2FA_ENROLLMENT_REQUIRED]: {
    title: `Register a security key`,
    message: () => `You need to register a security key before you can open the console.`,
  },
  [EAdminAuthErrorCodes.ADMIN_2FA_NOT_CONFIGURED]: {
    title: `Security keys are not configured`,
    message: () =>
      `This deployment cannot use security keys yet. Check WEBAUTHN_RP_ID and that the console is served over HTTPS.`,
  },
  [EAdminAuthErrorCodes.ADMIN_2FA_ATTEMPTS_EXHAUSTED]: {
    title: `Too many attempts`,
    message: () => `Too many failed attempts. Enter your password again to start over.`,
  },
  [EAdminAuthErrorCodes.ADMIN_2FA_LAST_CREDENTIAL]: {
    title: `Cannot remove your only key`,
    message: () => `Register a second security key before removing this one.`,
  },
  [EAdminAuthErrorCodes.ADMIN_2FA_CREDENTIAL_DISABLED]: {
    title: `Security key disabled`,
    message: (email) =>
      `Your security key was disabled because it looked copied, so this console stays locked. A new key can only be registered after a reset from a shell on the server: python manage.py disable_instance_admin_2fa --email ${resetCommandEmail(email)}`,
  },
};

export const authErrorHandler = (errorCode: EAdminAuthErrorCodes, email?: string): TAdminAuthErrorInfo | undefined => {
  const bannerAlertErrorCodes = [
    EAdminAuthErrorCodes.ADMIN_ALREADY_EXIST,
    EAdminAuthErrorCodes.REQUIRED_ADMIN_EMAIL_PASSWORD_FIRST_NAME,
    EAdminAuthErrorCodes.INVALID_ADMIN_EMAIL,
    EAdminAuthErrorCodes.INVALID_ADMIN_PASSWORD,
    EAdminAuthErrorCodes.REQUIRED_ADMIN_EMAIL_PASSWORD,
    EAdminAuthErrorCodes.ADMIN_AUTHENTICATION_FAILED,
    EAdminAuthErrorCodes.ADMIN_USER_ALREADY_EXIST,
    EAdminAuthErrorCodes.ADMIN_USER_DOES_NOT_EXIST,
    EAdminAuthErrorCodes.ADMIN_USER_DEACTIVATED,
    EAdminAuthErrorCodes.INSTANCE_NOT_CONFIGURED,
    EAdminAuthErrorCodes.PASSWORD_TOO_WEAK,
    // Fork (see FORK.md): second-factor codes surface the same way.
    ...SECOND_FACTOR_CODES,
  ];

  if (bannerAlertErrorCodes.includes(errorCode))
    return {
      type: EErrorAlertType.BANNER_ALERT,
      code: errorCode,
      title: errorCodeMessages[errorCode]?.title || "Error",
      message: errorCodeMessages[errorCode]?.message(email) || "Something went wrong. Please try again.",
    };

  return undefined;
};
