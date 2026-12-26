/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, type ReactNode } from "react";
import { observer } from "mobx-react";
import useSWR, { SWRConfig } from "swr";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
import {
  InstanceNotReady,
  InstanceRateLimitedMessage,
  MaintenanceMessage,
  MaintenanceView,
} from "@/components/instance";
// hooks
import { rememberFailurePageBranding } from "@/helpers/failure-page-branding";
import { applyInstanceFavicon } from "@/helpers/instance-favicon";
import { instanceRetryDelay, isRateLimited } from "@/helpers/instance-rate-limit";
import { useInstance } from "@/hooks/store/use-instance";

type TInstanceWrapper = {
  children: ReactNode;
};

const InstanceWrapper = observer(function InstanceWrapper(props: TInstanceWrapper) {
  const { children } = props;
  // store
  const { isLoading, instance, error, fetchInstanceInfo, config } = useInstance();
  // Kept while it can still be asked for: the failure pages below render when
  // this very endpoint could not be reached.
  rememberFailurePageBranding(config);

  // In an effect because it touches the document: the icon links come from
  // `links()` in root.tsx, which cannot see instance configuration.
  useEffect(() => {
    applyInstanceFavicon(config?.favicon_url);
  }, [config?.favicon_url]);

  // The one waiting retry after a 429. SWR also reads again when the browser comes
  // back online; without this each refused read would start its own chain.
  const retryTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(retryTimer.current), []);

  const { isLoading: isInstanceSWRLoading, error: instanceSWRError } = useSWR<unknown>(
    "INSTANCE_INFORMATION",
    async () => await fetchInstanceInfo(),
    {
      revalidateOnFocus: false,
      onSuccess: () => clearTimeout(retryTimer.current),
      onErrorRetry: (err, key, swrConfig, revalidate, options) => {
        clearTimeout(retryTimer.current);
        if (isRateLimited(err))
          retryTimer.current = setTimeout(() => void revalidate(options), instanceRetryDelay(err));
        else SWRConfig.defaultValue.onErrorRetry(err, key, swrConfig, revalidate, options);
      },
    }
  );
  const rateLimited = isRateLimited(instanceSWRError);

  // Before the loading state, so that the message stays while a retry runs.
  if (rateLimited && !instance)
    return (
      <MaintenanceView>
        <InstanceRateLimitedMessage />
      </MaintenanceView>
    );

  // loading state
  if ((isLoading || isInstanceSWRLoading) && !instance)
    return (
      <div className="relative flex h-screen w-full items-center justify-center">
        <LogoSpinner />
      </div>
    );

  // A 429 after the instance was read says nothing about the page already open.
  if (instanceSWRError && !rateLimited)
    return (
      <MaintenanceView>
        <MaintenanceMessage />
      </MaintenanceView>
    );

  // something went wrong while in the request
  if (error && error?.status === "error" && !rateLimited) return <>{children}</>;

  // instance is not ready and setup is not done
  if (instance?.is_setup_done === false) return <InstanceNotReady />;

  return <>{children}</>;
});

export default InstanceWrapper;
