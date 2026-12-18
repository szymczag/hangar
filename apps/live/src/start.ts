/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { logger } from "@plane/logger";
import { AppError } from "@/lib/errors";
import { createShutdownHandler } from "@/lib/shutdown";
import { Server, SHUTDOWN_TIMEOUT_MS } from "./server";

let server: Server | undefined;

async function startServer() {
  server = new Server();
  try {
    await server.initialize();
    server.listen();
  } catch (error) {
    logger.error("Failed to start server:", error);
    process.exit(1);
  }
}

startServer();

// SIGTERM (container stop) and SIGINT stop the server gracefully. The server's own deadline rejects first; this
// one also covers a Redis disconnect that hangs after it.
const shutdown = createShutdownHandler({
  destroy: () => server?.destroy() ?? Promise.resolve(),
  exit: (code) => process.exit(code),
  timeoutMs: SHUTDOWN_TIMEOUT_MS + 1_000,
});
process.on("SIGTERM", (signal) => void shutdown(signal));
process.on("SIGINT", (signal) => void shutdown(signal));

process.on("unhandledRejection", (err: Error) => {
  const error = new AppError(err);
  logger.error(`[UNHANDLED_REJECTION]`, error);
});

process.on("uncaughtException", (err: Error) => {
  const error = new AppError(err);
  logger.error(`[UNCAUGHT_EXCEPTION]`, error);
});
