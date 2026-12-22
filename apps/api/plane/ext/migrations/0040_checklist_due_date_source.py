# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import migrations, models

# Existing rows cannot say who set their date: the checklist and a person write
# the same column. A subtask that still has no due date is one the checklist has
# not dated yet -- the old code filled exactly those in when the workshop was
# scheduled -- so it is marked as the checklist's and keeps being filled in. A
# subtask with a date stays manual: moving a date somebody chose would be the
# expensive mistake, and the cost of the other one is a date that stops
# following its workshop until someone clears it.
#
# The column has a database default as well as Django's, so code that does not
# know it -- 0.9.9, after a rollback by images alone -- can still insert rows.
MARK_UNDATED_AS_SYSTEM = """
UPDATE ext_workshop_checklist_origins AS origin
SET due_date_source = 'system'
FROM issues AS issue
WHERE issue.id = origin.issue_id
  AND issue.target_date IS NULL
"""


class Migration(migrations.Migration):
    dependencies = [
        ("ext", "0039_default_working_hours"),
    ]

    operations = [
        migrations.AddField(
            model_name="workshopchecklistorigin",
            name="due_date_source",
            field=models.CharField(
                choices=[("system", "Set by the checklist"), ("manual", "Set by hand")],
                db_default="manual",
                default="manual",
                max_length=10,
            ),
        ),
        migrations.RunSQL(MARK_UNDATED_AS_SYSTEM, reverse_sql=migrations.RunSQL.noop),
    ]
