/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { RawData, WebSocket } from "ws";

// Hocuspocus queues every message of a socket that has not authenticated yet, so what such a socket may send, and for
// how long, is bounded.
export const UNAUTHENTICATED_MAX_BYTES = 1024 * 1024;
export const UNAUTHENTICATED_TIMEOUT_MS = 10_000;
// Largest frame any socket may send (ws defaults to 100 MiB). Twice the API's default request limit
// (FILE_SIZE_LIMIT, 5 MiB), which a stored page's binary, HTML and JSON share, so no page the API stores needs a larger
// update.
export const WS_MAX_PAYLOAD_BYTES = 10 * 1024 * 1024;

export const POLICY_VIOLATION = 1008;

// ws 7 (under express-ws) delivers text frames as strings, which have no byteLength.
const byteLength = (data: RawData | string): number => {
  if (typeof data === "string") return Buffer.byteLength(data);
  if (Array.isArray(data)) return data.reduce((total, chunk) => total + chunk.length, 0);
  return data.byteLength;
};

/**
 * Closes the socket with 1008 and drops it if it is not authenticated within the deadline, or sends more than the byte
 * budget, text and binary frames together, before it is.
 * @returns a function to call once a page on the socket has been authorized
 */
export const guardUnauthenticatedSocket = (
  ws: WebSocket,
  { maxBytes = UNAUTHENTICATED_MAX_BYTES, timeoutMs = UNAUTHENTICATED_TIMEOUT_MS } = {}
): (() => void) => {
  let received = 0;
  const release = () => {
    clearTimeout(timer);
    ws.off("message", onMessage);
    ws.off("close", release);
  };
  const reject = () => {
    release();
    // close() alone keeps the socket readable until the peer answers (up to 30 s), so it is also dropped.
    ws.close(POLICY_VIOLATION, "Authentication required");
    ws.terminate();
  };
  const onMessage = (data: RawData | string) => {
    received += byteLength(data);
    if (received > maxBytes) reject();
  };
  const timer = setTimeout(reject, timeoutMs);
  ws.on("message", onMessage);
  ws.once("close", release);
  return release;
};
