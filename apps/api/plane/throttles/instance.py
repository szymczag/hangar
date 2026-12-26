# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework.throttling import AnonRateThrottle


class InstanceReadThrottle(AnonRateThrottle):
    """Per-address limit on what every page load reads (``INSTANCE_RATE_LIMIT``).

    The instance information and the maintenance notice. The web app's session
    never authenticates on /api/instances/, so signed-in people count here too.
    With the anonymous scope, 31 page loads a minute from one address, an office
    for example, used up the budget of every anonymous endpoint and got no page.
    Both answers are cached, so a higher limit is cheap.
    """

    scope = "instance_read"


class InstanceReadThrottleMixin:
    """Use ``InstanceReadThrottle`` for GET; other methods keep the view's throttles.

    Put it before the base view class.
    """

    def get_throttles(self):
        if self.request.method == "GET":
            return [InstanceReadThrottle()]
        return super().get_throttles()
