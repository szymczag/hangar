/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { connectedPayload } from "@hocuspocus/server";
import type { RawData, WebSocket } from "ws";
import type { HocusPocusServerContext } from "@/types";

// Hocuspocus queues, per socket and without limit, every message for a page whose connection on that socket is not
// open: before any page is authorized, while a page loads, and for good after a page is refused. What such a socket may
// queue, and how long it may stay unauthenticated, is bounded.
export const QUEUED_MAX_BYTES = 1024 * 1024;
// A browser editor opens one page per socket.
export const QUEUED_MAX_DOCUMENTS = 8;
export const UNAUTHENTICATED_TIMEOUT_MS = 10_000;
// Largest frame any socket may send (ws defaults to 100 MiB). Twice the API's default request limit
// (FILE_SIZE_LIMIT, 5 MiB), which a stored page's binary, HTML and JSON share, so no page the API stores needs a larger
// update. Live does not read FILE_SIZE_LIMIT; raising it above 10 MiB does not raise this ceiling.
export const WS_MAX_PAYLOAD_BYTES = 10 * 1024 * 1024;

export const POLICY_VIOLATION = 1008;

export type SocketGuard = {
  // A page on the socket was authorized: the deadline no longer applies.
  markAuthenticated: () => void;
  // The page's connection is open and its queued messages were handed to it.
  documentOpened: (documentName: string) => void;
  // The page's connection closed; Hocuspocus queues its messages again.
  documentClosed: (documentName: string) => void;
};

// ws 7 (under express-ws) delivers text frames as strings, which have no byteLength.
const byteLength = (data: RawData | string): number => {
  if (typeof data === "string") return Buffer.byteLength(data);
  if (Array.isArray(data)) return data.reduce((total, chunk) => total + chunk.length, 0);
  return data.byteLength;
};

// Decodes the page name that opens every Hocuspocus message as Hocuspocus does (lib0 readVarString).
const nameDecoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
const documentNameOf = (data: RawData | string): string | null => {
  if (typeof data === "string") return null;
  const bytes = Array.isArray(data) ? Buffer.concat(data) : new Uint8Array(data);
  let length = 0;
  let position = 0;
  for (let shift = 0; ; shift += 7) {
    if (position >= bytes.length || shift > 28) return null;
    const byte = bytes[position++];
    length += (byte & 0x7f) * 2 ** shift;
    if (byte < 0x80) break;
  }
  if (position + length > bytes.length) return null;
  try {
    return nameDecoder.decode(bytes.subarray(position, position + length));
  } catch {
    return null;
  }
};

/**
 * Closes the socket with 1008 and drops it if no page on it is authorized within the deadline, or if the messages it
 * sends for pages without an open connection exceed the byte budget or name more than the allowed number of pages.
 * Frames Hocuspocus cannot attribute to a page count toward the bytes and are never released.
 */
export const guardUnauthenticatedSocket = (
  ws: WebSocket,
  { maxBytes = QUEUED_MAX_BYTES, maxDocuments = QUEUED_MAX_DOCUMENTS, timeoutMs = UNAUTHENTICATED_TIMEOUT_MS } = {}
): SocketGuard => {
  const open = new Set<string>();
  const queued = new Map<string, number>();
  // Hocuspocus re-emits a page's queued frames once its connection opens; they were counted on arrival.
  const counted = new WeakSet<object>();
  let queuedBytes = 0;
  let authenticated = false;
  const stop = () => {
    clearTimeout(timer);
    ws.off("message", onMessage);
    ws.off("close", stop);
  };
  const reject = (reason: string) => {
    stop();
    // close() alone keeps the socket readable until the peer answers (up to 30 s), so it is also dropped.
    ws.close(POLICY_VIOLATION, reason);
    ws.terminate();
  };
  const onMessage = (data: RawData | string) => {
    const name = documentNameOf(data);
    if (name !== null && open.has(name)) return;
    if (typeof data !== "string") {
      if (counted.has(data)) return;
      counted.add(data);
    }
    const bytes = byteLength(data);
    queuedBytes += bytes;
    if (name !== null) queued.set(name, (queued.get(name) ?? 0) + bytes);
    if (queuedBytes > maxBytes || queued.size > maxDocuments) {
      reject(authenticated ? "Too many unopened documents" : "Authentication required");
    }
  };
  const timer = setTimeout(() => reject("Authentication required"), timeoutMs);
  ws.on("message", onMessage);
  ws.once("close", stop);
  return {
    markAuthenticated: () => {
      authenticated = true;
      clearTimeout(timer);
    },
    documentOpened: (documentName) => {
      authenticated = true;
      clearTimeout(timer);
      open.add(documentName);
      queuedBytes -= queued.get(documentName) ?? 0;
      queued.delete(documentName);
    },
    documentClosed: (documentName) => {
      open.delete(documentName);
    },
  };
};

/**
 * Hocuspocus `connected` hook: tells the socket's guard which pages have an open connection. It runs before any
 * further message is read, and the connection's close callback runs as Hocuspocus forgets the page.
 */
export const connected = async ({ context, documentName, connection }: connectedPayload) => {
  const guard = context as Partial<HocusPocusServerContext>;
  if (!guard.documentOpened) return;
  guard.documentOpened(documentName);
  connection.onClose(() => guard.documentClosed?.(documentName));
};
