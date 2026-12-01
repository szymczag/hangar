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
// morgan writes its line once the request has ended -- the response finished,
// or the connection closed first (a client that aborts) -- and always a tick
// later (on-finished defers through setImmediate). The request itself needs the
// full address until then (React Router's Express adapter builds the Request
// from `req.originalUrl`), so the address is only rewritten for the log, on
// every path that ends a request:
//
// - Node's `http.server.response.finish` channel, published before the
//   response's `finish` listeners run;
// - the response's `close` event, which Node emits for every response, the
//   finished ones and the aborted ones (where `finish` never comes), in a
//   nextTick that runs before morgan's deferred write. The listener is added on
//   `http.server.request.start`, before any middleware runs.
//
// The query and fragment are dropped, and nothing is logged after a path
// segment named in REDACTED_PATH_SEGMENTS.

import { subscribe } from "node:diagnostics_channel";
import type { IncomingMessage, ServerResponse } from "node:http";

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

type LoggedRequest = IncomingMessage & { originalUrl?: string };
type RequestEvent = { request: LoggedRequest; response?: ServerResponse };

const redact = (request: LoggedRequest) => {
  try {
    const redacted = loggableUrl(request.originalUrl ?? request.url);
    request.originalUrl = redacted;
    request.url = redacted;
  } catch {
    // The request has ended; a failure here must not reach the server.
  }
};

/** For `http.server.response.finish`: the response was sent in full. */
export const createAccessLogRedactionListener = () => (message: unknown) => {
  try {
    redact((message as RequestEvent).request);
  } catch {
    // As above.
  }
};

/** For `http.server.request.start`: redact when the response closes, finished or aborted. */
export const createAccessLogCloseListener = () => (message: unknown) => {
  try {
    const { request, response } = message as RequestEvent;
    response?.once("close", () => redact(request));
  } catch {
    // A failure here must not reach the server.
  }
};

let installed = false;

/** Rewrites every request's logged URL as it finishes; idempotent. */
export const installAccessLogRedaction = () => {
  if (installed) return;
  installed = true;
  subscribe("http.server.response.finish", createAccessLogRedactionListener());
  subscribe("http.server.request.start", createAccessLogCloseListener());
};
