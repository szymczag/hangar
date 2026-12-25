# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.


def with_history_relations(queryset):
    """Load everything IssueActivitySerializer and IssueCommentSerializer read from a row's relations.

    Every row embeds its actor, project, workspace and work item. The three asset
    joins keep the avatar, cover and logo from costing a query per row. The work
    item's description is not serialized, so it is not read.
    """
    return queryset.select_related(
        "actor__avatar_asset", "issue", "project__cover_image_asset", "workspace__logo_asset"
    ).defer(
        "issue__description_json",
        "issue__description_html",
        "issue__description_stripped",
        "issue__description_binary",
    )
