# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Settings modules create LOG_DIR without failing when another process creates it first."""

import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

import pytest

SETTINGS_DIR = Path(__file__).resolve().parents[3] / "settings"


def _makedirs_after_a_concurrent_start(path, mode=0o777, exist_ok=False):
    """The directory appeared after any existence check: only exist_ok=True succeeds."""
    if not exist_ok:
        raise FileExistsError(path)


@pytest.mark.unit
@pytest.mark.parametrize("module_name", ["local", "production"])
def test_log_dir_creation_tolerates_a_concurrent_start(module_name):
    spec = importlib.util.spec_from_file_location(
        f"plane.settings._{module_name}_under_test", SETTINGS_DIR / f"{module_name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    with (
        patch.object(os.path, "exists", return_value=False),
        patch.object(os, "makedirs", side_effect=_makedirs_after_a_concurrent_start) as makedirs,
    ):
        spec.loader.exec_module(module)

    makedirs.assert_any_call(module.LOG_DIR, exist_ok=True)
