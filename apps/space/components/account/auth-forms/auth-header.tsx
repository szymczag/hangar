/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
// helpers
import { EAuthModes } from "@/types/auth";

type TAuthHeader = {
  authMode: EAuthModes;
};

type TAuthHeaderContent = {
  header: string;
  subHeader: string;
};

type TAuthHeaderDetails = {
  [mode in EAuthModes]: TAuthHeaderContent;
};

// i18n keys
const Titles: TAuthHeaderDetails = {
  [EAuthModes.SIGN_IN]: {
    header: "auth.sign_in.public_board.title",
    subHeader: "auth.sign_in.public_board.description",
  },
  [EAuthModes.SIGN_UP]: {
    header: "auth.sign_up.public_board.title",
    subHeader: "auth.sign_up.public_board.description",
  },
};

export function AuthHeader(props: TAuthHeader) {
  const { authMode } = props;

  const { t } = useTranslation();

  const { header, subHeader } = Titles[authMode];

  return (
    <>
      <div className="flex flex-col gap-1">
        <span className="text-h4-semibold text-primary">{t(header)}</span>
        <span className="text-h4-semibold text-placeholder">{t(subHeader)}</span>
      </div>
    </>
  );
}
