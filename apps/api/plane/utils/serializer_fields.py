# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Serializer fields that decode JSON themselves, with the nesting check first.

DRF's ``serializers.JSONField`` decodes a form or multipart value (and any
value when ``binary=True``) with ``json.loads``, after the request parser has
run. ``DepthLimitedJSONField`` checks that string before decoding it, as the
request parser does for a JSON body (see plane.utils.json_depth).

Every ModelSerializer maps ``models.JSONField`` to it (installed in
``plane.authentication.apps``), and serializers declare it instead of
``serializers.JSONField``.
"""

from django.db import models
from rest_framework import serializers

from plane.utils.json_depth import MAX_REQUEST_JSON_DEPTH, decode_json_bytes, json_depth_exceeds


class DepthLimitedJSONField(serializers.JSONField):
    """``serializers.JSONField`` refusing a JSON string nested deeper than ``max_depth`` before decoding it."""

    max_depth = MAX_REQUEST_JSON_DEPTH
    default_error_messages = {"json_too_deep": "Value is nested deeper than {max_depth} levels."}

    def to_internal_value(self, data):
        if self.binary or getattr(data, "is_json_string", False):
            text = data
            if isinstance(data, (bytes, bytearray)):
                try:
                    text = decode_json_bytes(data)
                except ValueError:
                    self.fail("invalid")
                data = text
            if isinstance(text, str) and json_depth_exceeds(text, self.max_depth):
                self.fail("json_too_deep", max_depth=self.max_depth)
        return super().to_internal_value(data)


def install_model_serializer_mapping():
    """Map ``models.JSONField`` to DepthLimitedJSONField for every ModelSerializer. Idempotent."""
    serializers.ModelSerializer.serializer_field_mapping[models.JSONField] = DepthLimitedJSONField
