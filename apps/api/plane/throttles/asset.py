# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework.throttling import SimpleRateThrottle


class AssetRateThrottle(SimpleRateThrottle):
    scope = "asset_id"

    def get_cache_key(self, request, view):
        asset_id = view.kwargs.get("asset_id")
        if not asset_id:
            return None
        return f"throttle_asset_{asset_id}"


class AssetUploadRateThrottle(AssetRateThrottle):
    """Per-user limit on new uploads (fork, see FORK.md row 214).

    ``AssetRateThrottle`` keys on the ``asset_id`` URL argument, which an upload
    does not have yet, so applied to an upload it would never limit anything.
    This keys on the caller instead, under its own configurable rate.
    """

    scope = "asset_upload"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return f"throttle_asset_upload_{request.user.pk}"
