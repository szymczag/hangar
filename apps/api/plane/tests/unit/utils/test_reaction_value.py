# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The stored form of a reaction (plane.utils.content_validator.is_valid_reaction).

A reaction is one emoji written as its decimal Unicode code points joined by
``-``, the form the reaction pickers send and ``stringToEmoji`` reads back.
"""

import pytest

from plane.utils.content_validator import MAX_REACTION_CODE_POINTS, is_valid_reaction

# Family: woman, medium skin tone, ZWJ, heart, VS16, ZWJ, kiss mark, ZWJ, man, dark skin tone.
LONG_ZWJ_SEQUENCE = "128105-127997-8205-10084-65039-8205-128139-8205-128104-127999"


@pytest.mark.unit
class TestIsValidReaction:
    @pytest.mark.parametrize(
        "value",
        [
            "128077",  # thumbs up
            "10084-65039",  # red heart with VS16
            "127462-127464",  # flag pair
            "128104-8205-128187",  # ZWJ sequence
            LONG_ZWJ_SEQUENCE,
            "9",
            "1114111",  # U+10FFFF, the last code point
            "-".join(["128077"] * MAX_REACTION_CODE_POINTS),
        ],
    )
    def test_accepts_decimal_code_points(self, value):
        assert is_valid_reaction(value)

    @pytest.mark.parametrize(
        "value",
        [
            "",
            "like",
            "smile",
            "1f44d",  # hexadecimal is not the stored form
            "👍",
            "128077-",
            "-128077",
            "128077--128077",
            "128077 ",
            " 128077",
            "+128077",
            "0128077",  # a leading zero would store the same emoji under a second value
            "1114112",  # U+110000, beyond Unicode
            "99999999",
            "55357",  # U+D83D, a surrogate
            "56832",  # U+DE00, a surrogate
            "١٢٨٠٧٧",  # non-ASCII digits
            "128077\n",
            "-".join(["128077"] * (MAX_REACTION_CODE_POINTS + 1)),
            None,
            128077,
            ["128077"],
        ],
    )
    def test_rejects_anything_else(self, value):
        assert not is_valid_reaction(value)
