# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db.models import Q
from django.db.models.expressions import Col
from django.db.models.lookups import IsNull


def _to_many_joins(queryset):
    """Aliases of the joined relations that can hold several rows for one row of the model."""
    return {
        alias
        for alias, join in queryset.query.alias_map.items()
        if getattr(join, "join_field", None) and join.join_field.one_to_many
    }


def _required_empty(queryset):
    """Aliases that must have no row at all (the "None" filters), so they cannot repeat one."""
    return {
        lookup.lhs.alias
        for lookup in queryset.query.where.children
        if isinstance(lookup, IsNull) and lookup.rhs and isinstance(lookup.lhs, Col) and not lookup.lhs.target.null
    }


def _has_negation(condition):
    return isinstance(condition, Q) and (condition.negated or any(map(_has_negation, condition.children)))


def filter_once(queryset, condition):
    """``queryset.filter(condition)``, with each row returned once.

    A condition on a to-many relation (labels, assignees, modules, ...) joins it, so a row
    comes back once for each related row that matches. Here such a condition selects ids in
    a subquery instead. It goes there whole: conditions on one relation select other rows
    when each gets a subquery of its own.
    """
    filtered = queryset.filter(condition)
    joined = _to_many_joins(queryset)
    if not _to_many_joins(filtered) - joined - _required_empty(filtered):
        return filtered
    if joined and _has_negation(condition):
        # What a negated condition selects depends on the joins the queryset already has
        ids = filtered.order_by()
    else:
        ids = queryset.model._base_manager.filter(condition)
    return queryset.filter(pk__in=ids.values("pk"))
