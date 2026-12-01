/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { redirect } from "react-router";
import type { Route } from "./+types/sign-in";

// Fork (see FORK.md row 230): the query goes along. A password reset that
// succeeded lands here as /sign-in?success=True, and sign-in (served at "/")
// shows its notice from that query; dropping it lost the notice.
export const clientLoader = ({ request }: Route.ClientLoaderArgs) => {
  throw redirect(`/${new URL(request.url).search}`);
};

export default function SignIn() {
  return null;
}
