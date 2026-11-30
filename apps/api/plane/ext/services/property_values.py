# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Writing a work item's custom property values as one bundle.

Two surfaces write the bundle: the ``property-values`` endpoint, for a work item
that already exists, and the create endpoints the web client uses, which take the
bundle inline as ``property_values`` so that a work item and its required values
are committed together or not at all. Both go through the rules here, so a value
written at create time is checked exactly like one written afterwards:

- the properties are those of the work item's own type, as the server resolves
  it, linked to the work item's project; a property of any other type is
  refused;
- every required property of that type must carry a value;
- each value is validated and coerced by its property type.

Who may write is decided by the caller's endpoint, which must allow only project
ADMINs and MEMBERs, as the ``property-values`` endpoint does.
"""

from plane.ext.models import IssueProperty, IssuePropertyValue
from plane.ext.services.workshop_properties import sync_trainer_assignees
from plane.ext.utils.property_validators import validate_property_values


class PropertyValuesError(Exception):
    """The bundle as a whole is unacceptable: its shape, or which keys it holds."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def writable_properties(*, workspace_id, project_id, issue_type_id) -> dict:
    """The active properties a work item of this type in this project can hold."""
    if issue_type_id is None:
        return {}
    return {
        str(prop.id): prop
        for prop in IssueProperty.objects.filter(
            workspace_id=workspace_id,
            issue_type__project_issue_types__project_id=project_id,
            issue_type_id=issue_type_id,
            is_active=True,
            deleted_at__isnull=True,
        )
    }


def check_property_values_bundle(payload, writable: dict) -> None:
    """Refuse a bundle that is not a map, names a foreign property or omits a required one."""
    if not isinstance(payload, dict):
        raise PropertyValuesError("Expected a property→values map")

    unknown = [key for key in payload.keys() if key not in writable]
    if unknown:
        raise PropertyValuesError(f"Unknown properties: {unknown}")

    missing_required = [
        prop.display_name
        for key, prop in writable.items()
        if prop.is_required
        and (
            key not in payload
            or not isinstance(payload[key], list)
            or not any(v not in (None, "") for v in payload[key])
        )
    ]
    if missing_required:
        raise PropertyValuesError(f"Required properties missing: {missing_required}")


def resolve_property_value_rows(payload, writable: dict, project_id) -> list:
    """Check the bundle and validate every value, writing nothing.

    Returns ``[(property, [row kwargs, ...]), ...]`` for
    :func:`replace_property_values`. Raises :class:`PropertyValuesError` for the
    bundle and DRF ``ValidationError`` for a single value.
    """
    check_property_values_bundle(payload, writable)
    return [(writable[key], validate_property_values(writable[key], raw, project_id)) for key, raw in payload.items()]


def replace_property_values(issue, resolved: list, *, actor=None) -> None:
    """Replace the work item's values with the resolved bundle.

    Call inside a transaction. Values held under another type are dropped, and
    the trainers a Workshop names become its assignees.
    """
    IssuePropertyValue.objects.filter(issue=issue).exclude(property__issue_type_id=issue.type_id).delete()
    for prop, rows in resolved:
        IssuePropertyValue.objects.filter(issue=issue, property=prop).delete()
        IssuePropertyValue.objects.bulk_create(
            IssuePropertyValue(
                issue=issue,
                property=prop,
                project_id=issue.project_id,
                workspace_id=issue.workspace_id,
                **row,
            )
            for row in rows
        )
    # Naming somebody as a trainer of a Workshop assigns them to it: the
    # ledger, the planner and the schedule editor all ask the work item's
    # assignees who is delivering it.
    sync_trainer_assignees(issue, actor=actor)
