/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";

export type TDeferredModule<TModule> = {
  /** The module, once it has loaded. */
  current: () => TModule | undefined;
  /** Loads the module, once. A failed load stays failed: browsers do not request the module again until a reload. */
  load: () => Promise<TModule>;
};

const failuresInPlace = new WeakSet<object>();

/**
 * Imports a file whose absence the caller handles itself, by showing or leaving out something in its
 * place. The page-wide recovery from missing files reloads the page, and with it any unsaved text, so
 * it leaves these failures alone.
 */
export async function importInPlace<TModule>(importModule: () => Promise<TModule>): Promise<TModule> {
  try {
    return await importModule();
  } catch (error) {
    if (error instanceof Error) failuresInPlace.add(error);
    throw error;
  }
}

/** Whether the error comes from an import made with `importInPlace`. */
export const hasFailedInPlace = (error: unknown) => error instanceof Error && failuresInPlace.has(error);

/**
 * Defers a module that a page needs only later: `deferModule(() => import("./editor"))`.
 *
 * Unlike `React.lazy`, a module that is already loaded renders at once, without a fallback in
 * between, and a failed load is shown in place instead of by an error boundary.
 */
export function deferModule<TModule>(importModule: () => Promise<TModule>): TDeferredModule<TModule> {
  let loaded: TModule | undefined;
  let request: Promise<TModule> | undefined;

  const requestModule = async () => {
    loaded = await importInPlace(importModule);
    return loaded;
  };

  return {
    current: () => loaded,
    load: () => (request ??= requestModule()),
  };
}

/**
 * Loads the deferred module when the component mounts. `module` is undefined until it is there.
 * Without a deferred module nothing is loaded, for a component that may not need it.
 */
export function useDeferredModule<TModule>(deferred: TDeferredModule<TModule> | undefined) {
  const [module, setModule] = useState(() => deferred?.current());
  const [hasFailed, setHasFailed] = useState(false);

  useEffect(() => {
    if (!deferred) return;
    let isMounted = true;
    deferred.load().then(
      (loaded) => isMounted && setModule(() => loaded),
      (error) => {
        console.error(error);
        if (isMounted) setHasFailed(true);
      }
    );
    return () => {
      isMounted = false;
    };
  }, [deferred]);

  return { module, hasFailed };
}
