# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework.exceptions import NotAuthenticated
from rest_framework.throttling import SimpleRateThrottle


class AssetRateThrottle(SimpleRateThrottle):
    scope = "asset_id"

    def get_cache_key(self, request, view):
        asset_id = view.kwargs.get("asset_id")
        if not asset_id:
            return None
        return f"throttle_asset_{asset_id}"


class AssetUploadRateThrottle(AssetRateThrottle):
    """Per-user limit on new stored files (fork, see FORK.md rows 214 and 218).

    ``AssetRateThrottle`` keys on the ``asset_id`` URL argument, which an upload
    does not have yet, so applied to an upload it would never limit anything.
    This keys on the caller instead, under its own configurable rate. Every
    endpoint that creates a file asset shares the one key and rate, so the
    budget holds across them and switching endpoints does not reset it.

    A request normally spends one unit. A view that creates several stored
    files in one request (a page duplicate copying its images) says how many
    through ``get_upload_cost(request)``; the cost is capped at the whole
    budget, so such a request can always succeed on an unspent budget.

    An unauthenticated caller is refused rather than keyed on its address. No
    upload route admits one, and the address DRF reports comes from
    ``X-Forwarded-For`` whenever ``NUM_PROXIES`` is set, a header a client can
    write, so it is no key for a security budget.
    """

    scope = "asset_upload"

    def get_cache_key(self, request, view):
        return f"throttle_asset_upload_{request.user.pk}"

    def allow_request(self, request, view):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            raise NotAuthenticated()
        if self.rate is None:
            return True

        get_cost = getattr(view, "get_upload_cost", None)
        cost = 1 if get_cost is None else get_cost(request)
        cost = min(max(int(cost), 0), self.num_requests)
        if cost == 0:
            return True

        self.key = self.get_cache_key(request, view)
        self.history = self.cache.get(self.key, [])
        self.now = self.timer()
        while self.history and self.history[-1] <= self.now - self.duration:
            self.history.pop()
        if len(self.history) + cost > self.num_requests:
            return self.throttle_failure()
        self.history[:0] = [self.now] * cost
        self.cache.set(self.key, self.history, self.duration)
        return True


class AssetUploadThrottleMixin:
    """Add ``AssetUploadRateThrottle`` to POST, the method that creates an upload.

    Put it before the base view class. Reads, completion (PATCH) and deletion
    keep the view's other throttles only. A view may define
    ``get_upload_cost(request)`` when one POST stores more than one file.
    """

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method == "POST":
            throttles.append(AssetUploadRateThrottle())
        return throttles
