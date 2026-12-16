# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.apps import AppConfig


class AuthConfig(AppConfig):
    name = "plane.authentication"

    def ready(self):
        # Fork (see FORK.md row 226): every throttle, DRF's own included, reads
        # the client address through the helper the logs and audit records use,
        # so a per-address limit and the address it records always agree.
        from rest_framework.throttling import BaseThrottle

        from plane.utils.ip_address import throttle_get_ident

        BaseThrottle.get_ident = throttle_get_ident

        # Fork (see FORK.md row 248): every ModelSerializer decodes a JSON
        # model field's form or multipart value with the nesting check first.
        from plane.utils.serializer_fields import install_model_serializer_mapping

        install_model_serializer_mapping()
