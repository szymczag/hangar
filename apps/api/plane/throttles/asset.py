# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from collections.abc import Mapping

from rest_framework.exceptions import NotAuthenticated, Throttled
from rest_framework.throttling import SimpleRateThrottle


class AssetRateThrottle(SimpleRateThrottle):
    scope = "asset_id"

    def get_cache_key(self, request, view):
        asset_id = view.kwargs.get("asset_id")
        if not asset_id:
            return None
        return f"throttle_asset_{asset_id}"


# Not an authentication error, so not in AUTHENTICATION_ERROR_CODES (every code
# there needs a sign-in message); the exception handler emits it from here.
UPLOAD_EXCEEDS_BUDGET_ERROR = {"error_code": 5901, "error_message": "UPLOAD_EXCEEDS_BUDGET"}


class UploadExceedsBudget(Throttled):
    """A request that stores more files than the whole upload budget.

    Waiting never lets it through, so it carries no ``Retry-After``. The
    exception handler answers it with ``UPLOAD_EXCEEDS_BUDGET_ERROR`` (5901),
    so a client can tell it from a 429 that only lacks the header (a proxy's
    429, a stripped header, a wait DRF could not compute).
    """

    default_detail = "Request stores more files than the upload budget allows."
    default_code = "upload_exceeds_budget"


class AssetUploadRateThrottle(AssetRateThrottle):
    """Per-user limit on new stored files (fork, see FORK.md rows 214 and 218).

    ``AssetRateThrottle`` keys on the ``asset_id`` URL argument, which an upload
    does not have yet, so applied to an upload it would never limit anything.
    This keys on the caller instead, under its own configurable rate. Every
    endpoint that creates a file asset shares the one key and rate, so the
    budget holds across them and switching endpoints does not reset it.

    A request normally spends one unit. A view that stores several files in one
    request (a page duplicate copying its images) says how many through
    ``get_upload_cost(request)``. A cost above the whole budget is refused
    outright: it could never be met, and charging less than the files stored
    would break the rule that a request never stores more than it paid for.
    The charged cost is left on the view as ``charged_upload_cost`` so the view
    can bound what it stores by it.

    An unauthenticated caller is refused rather than keyed on its address. No
    upload route admits one, and DRF's client address comes from
    ``X-Forwarded-For``, which a client can write: its last entries when
    ``NUM_PROXIES`` is set, the whole header when it is not.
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
        cost = max(int(1 if get_cost is None else get_cost(request)), 0)
        self.oversized = cost > self.num_requests
        if self.oversized:
            return False
        view.charged_upload_cost = cost
        if cost == 0:
            return True

        self.key = self.get_cache_key(request, view)
        self.history = self.cache.get(self.key, [])
        self.now = self.timer()
        while self.history and self.history[-1] <= self.now - self.duration:
            self.history.pop()
        if len(self.history) + cost > self.num_requests:
            view.charged_upload_cost = None
            return self.throttle_failure()
        self.history[:0] = [self.now] * cost
        self.cache.set(self.key, self.history, self.duration)
        return True

    def wait(self):
        # Waiting never lets an oversized request through, so promise nothing.
        if getattr(self, "oversized", False):
            return None
        return super().wait()


class PageDuplicateRateThrottle(SimpleRateThrottle):
    """Per-user limit on page duplicate requests (``PAGE_DUPLICATE_RATE_LIMIT``).

    The images a duplicate copies spend the upload budget; this also bounds
    duplicates of pages without images and the work of counting the images.
    """

    scope = "page_duplicate"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class IssueExportRateThrottle(SimpleRateThrottle):
    """Per-user limit on work item export requests (``ISSUE_EXPORT_RATE_LIMIT``).

    Each export queues a background job that reads the exported projects and
    stores an export file; the file also spends one unit of the upload budget.
    """

    scope = "issue_export"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class IssueCopyRateThrottle(SimpleRateThrottle):
    """Per-user limit on copies with sub-work items (``ISSUE_COPY_RATE_LIMIT``).

    One such request creates up to 100 work items and stores up to 50 image
    files, which are not charged to the upload budget. Only a request that
    carries ``copy_sub_items_from`` spends the limit; every other request to
    the view, ordinary creation included, is neither counted nor refused.
    """

    scope = "issue_copy"

    def get_cache_key(self, request, view):
        if request.method != "POST" or not request.user or not request.user.is_authenticated:
            return None
        if not isinstance(request.data, Mapping) or not request.data.get("copy_sub_items_from"):
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class AssetUploadThrottleMixin:
    """Add ``AssetUploadRateThrottle`` to POST, the method that creates an upload.

    Put it before the base view class. Reads, completion (PATCH) and deletion
    keep the view's other throttles only. A view may define
    ``get_upload_cost(request)`` when one POST stores more than one file.

    The upload budget is checked last and only when every other throttle of
    the view allowed the request, so a request another throttle refuses neither
    spends the budget nor runs ``get_upload_cost``.
    """

    charged_upload_cost = None

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method == "POST":
            throttles.append(AssetUploadRateThrottle())
        return throttles

    def check_throttles(self, request):
        throttles = self.get_throttles()
        upload = [t for t in throttles if isinstance(t, AssetUploadRateThrottle)]
        durations = [t.wait() for t in throttles if t not in upload and not t.allow_request(request, self)]
        if not durations:
            refused = [t for t in upload if not t.allow_request(request, self)]
            if any(getattr(t, "oversized", False) for t in refused):
                raise UploadExceedsBudget()
            durations = [t.wait() for t in refused]
        if durations:
            self.throttled(request, max((d for d in durations if d is not None), default=None))
