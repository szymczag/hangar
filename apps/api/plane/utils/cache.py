# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import re
from functools import wraps

# Django imports
from django.conf import settings
from django.core.cache import cache

# Third party imports
from rest_framework.response import Response


# Fork (FORK.md row 330): the name of every cached response starts with this, so
# that a start of the API can remove them (clear_cached_responses) and nothing
# else. All other keys outlive a start and an upgrade: a release that changes what
# one of them holds must change its name too.
RESPONSE_KEY_PREFIX = "response:"


def generate_cache_key(custom_path, auth_header=None):
    """Generate a cache key with the given params"""
    if auth_header:
        key_data = f"{custom_path}:{auth_header}"
    else:
        key_data = custom_path
    return f"{RESPONSE_KEY_PREFIX}{key_data}"


def clear_cached_responses():
    """Remove every cached response. SCAN, not KEYS, in steps larger than the default of 10."""
    cache.delete_pattern(f"{RESPONSE_KEY_PREFIX}*", itersize=1000)


def cache_response(timeout=60 * 60, path=None, user=True):
    """decorator to create cache per user"""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(instance, request, *args, **kwargs):
            # Function to generate cache key
            auth_header = None if request.user.is_anonymous else str(request.user.id) if user else None
            custom_path = path if path is not None else request.get_full_path()
            key = generate_cache_key(custom_path, auth_header)
            cached_result = cache.get(key)

            if cached_result is not None:
                return Response(cached_result["data"], status=cached_result["status"])
            response = view_func(instance, request, *args, **kwargs)
            if response.status_code == 200 and not settings.DEBUG:
                cache.set(
                    key,
                    {"data": response.data, "status": response.status_code},
                    timeout,
                )

            return response

        return _wrapped_view

    return decorator


_GLOB_SPECIAL = re.compile(r"([\\*?\[\]])")


def _glob_escape(value):
    """Escape Redis glob characters so that the value matches only itself."""
    return _GLOB_SPECIAL.sub(r"\\\1", value)


def invalidate_cache_directly(path=None, url_params=False, user=True, request=None, multiple=False):
    if url_params and path:
        path_with_values = path
        # Assuming `kwargs` could be passed directly if needed, otherwise, skip this part
        for key, value in request.resolver_match.kwargs.items():
            path_with_values = path_with_values.replace(f":{key}", str(value))
        custom_path = path_with_values
    else:
        custom_path = path if path is not None else request.get_full_path()
    auth_header = None if request and request.user.is_anonymous else str(request.user.id) if user else None
    key = generate_cache_key(custom_path, auth_header)

    if multiple:
        # SCAN (delete_pattern), never KEYS, which blocks Redis while it walks
        # the whole keyspace; the key itself matches literally.
        path_key = key.removeprefix(RESPONSE_KEY_PREFIX)
        cache.delete_pattern(f"{RESPONSE_KEY_PREFIX}*{_glob_escape(path_key)}*")
    else:
        cache.delete(key)


def invalidate_cache(path=None, url_params=False, user=True, multiple=False):
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(instance, request, *args, **kwargs):
            # invalidate the cache
            invalidate_cache_directly(
                path=path,
                url_params=url_params,
                user=user,
                request=request,
                multiple=multiple,
            )
            return view_func(instance, request, *args, **kwargs)

        return _wrapped_view

    return decorator
