# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.contrib.auth import login
from django.conf import settings
from django.utils import timezone

# Module imports
from plane.utils.host import base_host
from plane.utils.ip_address import get_client_ip, get_user_agent

# The columns a sign-in or sign-out writes. Saves of this metadata name them in
# update_fields, so they never rewrite the password or any other column.
# User.save() rotates token and token_updated_at whenever token_updated_at is
# set, so both are part of each list.
SIGN_IN_UPDATE_FIELDS = [
    "is_active",
    "last_active",
    "last_login_time",
    "last_login_ip",
    "last_login_uagent",
    "token",
    "token_updated_at",
    "updated_at",
]
# Marks a session created by the instance-console sign-in. SessionMiddleware
# honours a signed-in session on admin paths only when it carries this marker.
ADMIN_SESSION_KEY = "hangar_admin_console"

SIGN_OUT_UPDATE_FIELDS = ["last_logout_ip", "last_logout_time", "token", "token_updated_at", "updated_at"]


def user_login(request, user, is_app=False, is_admin=False, is_space=False):
    login(request=request, user=user)

    # If is admin cookie set the custom age
    if is_admin:
        request.session.set_expiry(settings.ADMIN_SESSION_COOKIE_AGE)
        request.session[ADMIN_SESSION_KEY] = True

    device_info = {
        "user_agent": get_user_agent(request),
        "ip_address": get_client_ip(request=request),
        "domain": base_host(request=request, is_app=is_app, is_admin=is_admin, is_space=is_space),
    }
    request.session["device_info"] = device_info
    # Sensitive account operations can require proof that this session was
    # authenticated recently without relying on the user's historic login time.
    request.session["reauthenticated_at"] = timezone.now().isoformat()
    request.session.save()
    return
