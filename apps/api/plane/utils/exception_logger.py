# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import logging
import traceback

# Django imports
from django.conf import settings

# Module imports
from plane.utils.db_error_redaction import database_error, loggable_error, redacted_traceback


def log_exception(e, warning=False):
    # Log the error
    logger = logging.getLogger("plane.exception")

    # Fork (see FORK.md): a database error's message and DETAIL quote the
    # statement's values (a rejected users row holds the password hash). Log its
    # type, the constraint, table and column names and the stack frames only.
    if database_error(e) is not None:
        if warning:
            logger.warning(loggable_error(e))
        else:
            logger.error(redacted_traceback(e))
        return

    if warning:
        logger.warning(str(e))
    else:
        logger.exception(e)

    if settings.DEBUG:
        logger.debug(traceback.format_exc())
    return
