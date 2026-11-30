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
    """Per-user limit on new uploads (fork, see FORK.md rows 214 and 218).

    ``AssetRateThrottle`` keys on the ``asset_id`` URL argument, which an upload
    does not have yet, so applied to an upload it would never limit anything.
    This keys on the caller instead, under its own configurable rate. Every
    endpoint that creates a file asset shares the one key and rate, so the
    budget holds across them and switching endpoints does not reset it. An
    unauthenticated caller is keyed on its client address; no upload endpoint
    admits one today, so that only keeps a future anonymous upload limited.
    """

    scope = "asset_upload"

    def get_cache_key(self, request, view):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return f"throttle_asset_upload_{user.pk}"
        return f"throttle_asset_upload_ip_{self.get_ident(request)}"


class AssetUploadThrottleMixin:
    """Add ``AssetUploadRateThrottle`` to POST, the method that creates an upload.

    Put it before the base view class. Reads, completion (PATCH) and deletion
    keep the view's other throttles only.
    """

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method == "POST":
            throttles.append(AssetUploadRateThrottle())
        return throttles
