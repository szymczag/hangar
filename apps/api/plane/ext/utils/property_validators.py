# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Per-type validation/coercion for custom property values.

Values arrive from the client as lists of strings keyed by property id
(the bundle shape the web issue-modal provider produces). Each validator
returns the kwargs for one IssuePropertyValue row or raises ValidationError.
"""

import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import DecimalValidator
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework.exceptions import ValidationError

from plane.db.models import ProjectMember

from plane.ext.models import IssueProperty, IssuePropertyOption, PropertyTypeChoices


def is_blank_value(raw) -> bool:
    """No value: None, or text that is empty once whitespace is stripped."""
    return raw is None or str(raw).strip() == ""


def _validate_text(prop, raw, _project_id):
    value = str(raw)
    # PostgreSQL text cannot hold NUL; refuse it rather than fail on insert.
    if "\x00" in value:
        raise ValidationError({prop.display_name: "Text cannot contain NUL characters"})
    return {"value_text": value}


def _validate_number(prop, raw, _project_id):
    try:
        value = Decimal(str(raw))
        if not value.is_finite():
            raise InvalidOperation
        DecimalValidator(max_digits=24, decimal_places=6)(value)
        return {"value_number": value}
    except (InvalidOperation, ValueError, DjangoValidationError):
        raise ValidationError({prop.display_name: f"'{raw}' is not a valid number"})


def _validate_boolean(prop, raw, _project_id):
    normalized = str(raw).strip().lower()
    if normalized in ("true", "1"):
        return {"value_boolean": True}
    if normalized in ("false", "0"):
        return {"value_boolean": False}
    raise ValidationError({prop.display_name: f"'{raw}' is not a valid boolean"})


def _validate_date(prop, raw, _project_id):
    # parse_date/parse_datetime return None for the wrong shape but raise
    # ValueError for a well-formed impossible date ("2020-02-30").
    try:
        parsed = parse_datetime(str(raw))
        if parsed is None:
            date_only = parse_date(str(raw))
            if date_only is not None:
                parsed = datetime(date_only.year, date_only.month, date_only.day)
    except ValueError:
        parsed = None
    if parsed is None:
        raise ValidationError({prop.display_name: f"'{raw}' is not a valid date"})
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return {"value_date": parsed}


def _validate_option(prop, raw, _project_id):
    # The option must belong to this exact property — a foreign option id is
    # either a client bug or a cross-tenant probe.
    option = IssuePropertyOption.objects.filter(property=prop, pk=raw, is_active=True).first()
    if option is None:
        raise ValidationError({prop.display_name: "Invalid option"})
    return {"value_option": option}


def _validate_member(prop, raw, project_id):
    # Members must belong to the issue's project — never accept arbitrary
    # user ids (cross-tenant user enumeration / assignment).
    is_member = ProjectMember.objects.filter(project_id=project_id, member_id=raw, is_active=True).exists()
    if not is_member:
        raise ValidationError({prop.display_name: "User is not a member of this project"})
    return {"value_member_id": raw}


VALIDATORS = {
    PropertyTypeChoices.TEXT: _validate_text,
    PropertyTypeChoices.NUMBER: _validate_number,
    PropertyTypeChoices.BOOLEAN: _validate_boolean,
    PropertyTypeChoices.DATE: _validate_date,
    PropertyTypeChoices.SELECT: _validate_option,
    PropertyTypeChoices.MULTI_SELECT: _validate_option,
    PropertyTypeChoices.MEMBER: _validate_member,
}

MULTI_VALUE_TYPES = {PropertyTypeChoices.MULTI_SELECT, PropertyTypeChoices.MEMBER}

# Values that are ids: one id has many spellings (case, dashes, braces), so
# they are compared in canonical form, or the same id passes the duplicate
# check twice and the second row breaks the unique constraint.
ID_VALUE_TYPES = {PropertyTypeChoices.SELECT, PropertyTypeChoices.MULTI_SELECT, PropertyTypeChoices.MEMBER}


def _canonical_id(prop, raw) -> str:
    try:
        return str(uuid.UUID(str(raw).strip()))
    except (TypeError, ValueError, AttributeError):
        raise ValidationError({prop.display_name: f"'{raw}' is not a valid id"})


def validate_property_values(prop: IssueProperty, raw_values: list, project_id) -> list[dict]:
    """Validate the raw string values for one property.

    Returns a list of row kwargs for IssuePropertyValue creation.
    """
    if not isinstance(raw_values, list):
        raise ValidationError({prop.display_name: "Values must be a list"})

    values = [v for v in raw_values if not is_blank_value(v)]
    if prop.property_type in ID_VALUE_TYPES:
        values = [_canonical_id(prop, v) for v in values]

    if prop.is_required and not values:
        raise ValidationError({prop.display_name: "This property is required"})

    is_multi = prop.property_type in MULTI_VALUE_TYPES and prop.is_multi
    if not is_multi and len(values) > 1:
        raise ValidationError({prop.display_name: "Multiple values are not allowed"})

    validator = VALIDATORS[prop.property_type]
    rows = []
    seen = set()
    for raw in values:
        key = str(raw)
        if key in seen:
            continue
        seen.add(key)
        rows.append(validator(prop, raw, project_id))
    return rows
