# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from plane.utils.database_connections import release_database_connections


class ReleaseDatabaseConnectionMiddleware:
    """
    Give the request's database connections back as soon as its response is ready.

    Under ASGI Django does that only once the client has received the whole
    response, so with a connection pool a few clients that stop reading a large
    one would take every connection. A streaming response may still query while
    it is sent and keeps its connection. This must stay the outermost middleware.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not response.streaming:
            release_database_connections()
        return response
