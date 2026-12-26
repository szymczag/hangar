# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""RESTRICTED_WORKSPACE_SLUGS lists each reserved slug once."""

from collections import Counter

import pytest

from plane.utils.constants import RESTRICTED_WORKSPACE_SLUGS


@pytest.mark.unit
def test_restricted_workspace_slugs_have_no_duplicates():
    duplicates = sorted(slug for slug, count in Counter(RESTRICTED_WORKSPACE_SLUGS).items() if count > 1)
    assert duplicates == []


@pytest.mark.unit
@pytest.mark.parametrize("slug", ["config", "mobile", "monitor", "project-invitations"])
def test_slugs_stay_reserved(slug):
    assert slug in RESTRICTED_WORKSPACE_SLUGS
