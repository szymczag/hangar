/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { logger } from "@plane/logger";

type ShutdownOptions = {
  /** Stops the server: closes sockets, stores open documents and disconnects Redis. */
  destroy: () => Promise<void>;
  exit: (code: number) => void;
  /** Exit with 1 if `destroy` has not settled by then. */
  timeoutMs: number;
};

/**
 * Handler for SIGTERM and SIGINT. The first signal stops the server and exits 0 once it has stopped, or 1 if
 * stopping failed or did not finish within `timeoutMs`; a second signal exits 1 at once.
 */
export function createShutdownHandler({ destroy, exit, timeoutMs }: ShutdownOptions) {
  let stopping = false;
  return async (signal: NodeJS.Signals): Promise<void> => {
    if (stopping) {
      logger.warn(`Received ${signal} again during shutdown. Exiting without waiting.`);
      exit(1);
      return;
    }
    stopping = true;
    logger.info(`Received ${signal}. Closing connections and storing open documents...`);
    const timer = setTimeout(() => {
      logger.error(`Shutdown did not finish within ${timeoutMs} ms. Exiting.`);
      exit(1);
    }, timeoutMs);
    timer.unref();
    try {
      await destroy();
      logger.info("Server shut down gracefully");
      exit(0);
    } catch (error) {
      logger.error("Error during graceful shutdown:", error);
      exit(1);
    } finally {
      clearTimeout(timer);
    }
  };
}
