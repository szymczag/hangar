/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { useEffect, useRef } from "react";
import { observer } from "mobx-react";
import { useSearchParams, usePathname } from "next/navigation";
import useSWR from "swr";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
// helpers
import { isValidNextPath } from "@plane/utils";
import { EPageTypes } from "@/helpers/authentication.helper";
// hooks
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useUser, useUserProfile, useUserSettings } from "@/hooks/store/user";
import { useAppRouter } from "@/hooks/use-app-router";

type TPageType = EPageTypes;

type TAuthenticationWrapper = {
  children: ReactNode;
  pageType?: TPageType;
};

// Delegates to the shared isValidNextPath (@plane/utils) instead of a local
// reimplementation. A from-scratch version here previously resolved the
// value against location.origin and required the result to stay
// same-origin — which has its own gap: a next_path like "http:evil.com"
// resolves AS IF relative whenever the input's scheme happens to match the
// real origin's own scheme, e.g. any self-hosted deployment actually
// serving over plain http (verified directly: this bypasses the
// location.origin-based check on an http:// origin, though not on https://,
// since the schemes then differ). isValidNextPath closes this by requiring
// a literal leading "/" (and rejecting "//") before any URL-based
// comparison, so it doesn't depend on which scheme the real origin happens
// to use.
const isValidURL = isValidNextPath;

const PROFILE_SECURITY_SETTINGS_PATH = "/settings/profile/security";

export const AuthenticationWrapper = observer(function AuthenticationWrapper(props: TAuthenticationWrapper) {
  const pathname = usePathname();
  const router = useAppRouter();
  const searchParams = useSearchParams();
  const nextPath = searchParams.get("next_path");
  // props
  const { children, pageType = EPageTypes.AUTHENTICATED } = props;
  // hooks
  const { isLoading: isUserLoading, data: currentUser, fetchCurrentUser } = useUser();
  const { data: currentUserProfile } = useUserProfile();
  const { data: currentUserSettings } = useUserSettings();
  const { loader: workspacesLoader, workspaces } = useWorkspace();

  const { isLoading: isUserSWRLoading } = useSWR("USER_INFORMATION", async () => await fetchCurrentUser(), {
    revalidateOnFocus: false,
    shouldRetryOnError: false,
  });

  const isUserOnboard =
    currentUserProfile?.is_onboarded ||
    (currentUserProfile?.onboarding_step?.profile_complete &&
      currentUserProfile?.onboarding_step?.workspace_create &&
      currentUserProfile?.onboarding_step?.workspace_invite &&
      currentUserProfile?.onboarding_step?.workspace_join) ||
    false;

  const getWorkspaceRedirectionUrl = (): string => {
    let redirectionRoute = "/create-workspace";

    // validating the nextPath from the router query
    if (nextPath && isValidURL(nextPath.toString())) {
      redirectionRoute = nextPath.toString();
      return redirectionRoute;
    }

    // validate the last and fallback workspace_slug
    const currentWorkspaceSlug =
      currentUserSettings?.workspace?.last_workspace_slug || currentUserSettings?.workspace?.fallback_workspace_slug;

    // validate the current workspace_slug is available in the user's workspace list
    const isCurrentWorkspaceValid = Object.values(workspaces || {}).findIndex(
      (workspace) => workspace.slug === currentWorkspaceSlug
    );

    if (isCurrentWorkspaceValid >= 0) redirectionRoute = `/${currentWorkspaceSlug}`;

    return redirectionRoute;
  };

  const isResolving = (isUserSWRLoading || isUserLoading || workspacesLoader) && !currentUser?.id;

  // Where this page sends the visitor instead of rendering, or null to render it.
  //
  // Fork (see FORK.md row 230): decided here, followed in an effect. Upstream
  // called router.push() during render, so every render of the page asked for
  // another navigation. React Router 8.5 re-renders the outgoing page while the
  // next one is still in its transition (HydratedRouter recreates its framework
  // context on each location change, and the route tree re-renders with fresh
  // params), so a signed-in visitor on "/" pushed the workspace again on every
  // one of those renders: thousands of navigations a second, and the
  // destination never committed.
  const getRedirectRoute = (): string | null => {
    if (isResolving || pageType === EPageTypes.PUBLIC) return null;
    const signInRoute = `/${pathname ? `?next_path=${pathname}` : ``}`;

    if (pageType === EPageTypes.NON_AUTHENTICATED) {
      if (!currentUser?.id) return null;
      if (currentUserProfile?.id && isUserOnboard) return getWorkspaceRedirectionUrl();
      // A new account still follows next_path: an invite link is a public page,
      // and accepting the invitation there with its token is what gives the
      // account a workspace. Private pages send it on to /onboarding.
      return nextPath && isValidURL(nextPath) ? nextPath : "/onboarding";
    }

    if (pageType === EPageTypes.ONBOARDING) {
      if (!currentUser?.id) return signInRoute;
      return currentUserProfile?.id && isUserOnboard ? getWorkspaceRedirectionUrl() : null;
    }

    if (pageType === EPageTypes.SET_PASSWORD) {
      if (!currentUser?.id) return signInRoute;
      // Fork (see FORK.md): an account that already has a password changes it
      // in the security settings, onboarded or not. Upstream sent only an
      // onboarded one away (to its workspace) and showed the rest a form that
      // set-password refuses with PASSWORD_ALREADY_SET.
      return currentUser.is_password_autoset ? null : PROFILE_SECURITY_SETTINGS_PATH;
    }

    if (pageType === EPageTypes.AUTHENTICATED) {
      if (!currentUser?.id) return signInRoute;
      return currentUserProfile?.id && isUserOnboard ? null : "/onboarding";
    }

    return null;
  };

  const redirectRoute = getRedirectRoute();
  // The page this wrapper was rendered for, as React Router has committed it.
  const location = `${pathname}?${searchParams.toString()}`;
  // The last redirect this page asked for: its destination, from this location.
  // A redirect is a replace, made once per destination and location. A router
  // whose identity changes, or a re-render while the navigation is still
  // pending (the outgoing page keeps its committed location), must not ask
  // again; that is what looped in 0.9.0-rc.1. A location change that did not
  // reach the destination asks again, so a redirect that was lost is retried
  // rather than leaving this page blank.
  const requestedRedirectRef = useRef<string | null>(null);

  useEffect(() => {
    if (!redirectRoute) {
      requestedRedirectRef.current = null;
      return;
    }
    const request = `${redirectRoute}\n${location}`;
    if (requestedRedirectRef.current === request) return;
    requestedRedirectRef.current = request;
    router.replace(redirectRoute);
  }, [location, redirectRoute, router]);

  if (isResolving)
    return (
      <div className="relative flex h-screen w-full items-center justify-center">
        <LogoSpinner />
      </div>
    );

  if (redirectRoute) return <></>;

  return <>{children}</>;
});
