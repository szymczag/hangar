/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// react-router-serve, the server every space deployment runs, writes one access
// log line per request with morgan("tiny"): `:method :url :status …`, where
// :url is `req.originalUrl`. A password reset link opens
// /accounts/reset-password/?uidb64=…&token=…, so that line would carry the
// link; other pages carry codes, ids or search text in their query too.
//
// The log line is written after the response has finished, while the request
// itself needs the full address (React Router's Express adapter builds the
// Request from `req.originalUrl`). So the address is only rewritten for the log,
// on Node's `http.server.response.finish` channel, which is published before the
// response's `finish` listeners run and therefore before morgan reads it: the
// query and fragment are dropped, and nothing is logged after a path segment
// named in REDACTED_PATH_SEGMENTS.

import { subscribe } from "node:diagnostics_channel";
import type { IncomingMessage } from "node:http";

/** Path segments whose remainder is never logged (a reset link's uid and token, should one ever be a path). */
export const REDACTED_PATH_SEGMENTS = new Set(["reset-password"]);

/** The form of a request URL that may be logged: the path only, cut after a credential segment. */
export const loggableUrl = (url: string | undefined): string => {
  if (!url) return "";
  const path = url.split(/[?#]/, 1)[0];
  const segments = path.split("/");
  const index = segments.findIndex((segment) => REDACTED_PATH_SEGMENTS.has(segment.toLowerCase()));
  if (index === -1 || index === segments.length - 1) return path;
  const rest = segments.slice(index + 1).join("/");
  return rest === "" ? path : `${segments.slice(0, index + 1).join("/")}/[redacted]`;
};

type ResponseFinish = { request: IncomingMessage & { originalUrl?: string } };

export const createAccessLogRedactionListener = () => (message: unknown) => {
  try {
    const { request } = message as ResponseFinish;
    const redacted = loggableUrl(request.originalUrl ?? request.url);
    request.originalUrl = redacted;
    request.url = redacted;
  } catch {
    // The response is already sent; a failure here must not reach the server.
  }
};

let installed = false;

/** Rewrites every request's logged URL as it finishes; idempotent. */
export const installAccessLogRedaction = () => {
  if (installed) return;
  installed = true;
  subscribe("http.server.response.finish", createAccessLogRedactionListener());
};
