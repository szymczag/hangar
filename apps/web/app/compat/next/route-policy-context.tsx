/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { createContext, type ReactNode, useCallback, useContext, useMemo } from "react";

type TRouteParams = Readonly<Record<string, string | undefined>>;

type TRoutePolicy = {
  params: TRouteParams;
  normalizePath: (path: string) => string;
};

const RoutePolicyContext = createContext<TRoutePolicy>({
  params: {},
  normalizePath: (path) => path,
});

export const normalizeDefaultWorkspacePath = (path: string, workspaceSlug?: string): string => {
  if (!workspaceSlug || !path.startsWith("/")) return path;

  const [pathname, suffix = ""] = path.split(/(?=[?#])/u, 2);
  const escapedSlug = workspaceSlug.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&");
  const match = pathname.match(new RegExp(`^/${escapedSlug}/browse/([^/]+)/?$`, "u"));
  return match ? `/i/${match[1]}${suffix}` : path;
};

type TRoutePolicyProviderProps = {
  children: ReactNode;
  params: TRouteParams;
  defaultWorkspaceSlug?: string;
};

/**
 * The route params, as the same object for as long as their values are equal.
 *
 * React Router hands out a new params object every time the route tree
 * re-renders, and since 8.5 that happens on every location change, while the
 * outgoing page is still mounted (FORK.md row 230). Everything keyed on the
 * object -- this context, the router shim's memo, the effects that list the
 * router as a dependency -- then ran again for a navigation that changed
 * nothing they read.
 */
export function useStableRouteParams<T extends TRouteParams>(params: T): T {
  // React Router lists params in route order, so equal params serialise alike.
  const key = JSON.stringify(Object.entries(params).filter(([, value]) => value !== undefined));
  return useMemo(() => Object.fromEntries(JSON.parse(key) as [string, string][]) as T, [key]);
}

export function RoutePolicyProvider({
  children,
  params: routeParams,
  defaultWorkspaceSlug,
}: TRoutePolicyProviderProps) {
  const params = useStableRouteParams(routeParams);
  // Depends on the default workspace alone, so the router shim built on it
  // keeps its identity across navigations.
  const normalizePath = useCallback(
    (path: string) => normalizeDefaultWorkspacePath(path, defaultWorkspaceSlug),
    [defaultWorkspaceSlug]
  );
  const value = useMemo<TRoutePolicy>(() => {
    const effectiveParams =
      params.workItem && !params.workspaceSlug && defaultWorkspaceSlug
        ? { ...params, workspaceSlug: defaultWorkspaceSlug }
        : params;

    return { params: effectiveParams, normalizePath };
  }, [defaultWorkspaceSlug, normalizePath, params]);

  return <RoutePolicyContext.Provider value={value}>{children}</RoutePolicyContext.Provider>;
}

export const useRoutePolicy = () => useContext(RoutePolicyContext);
