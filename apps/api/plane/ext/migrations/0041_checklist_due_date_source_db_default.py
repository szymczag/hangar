# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import migrations, models

# 0040 added `due_date_source` with a Django default only. Code that does not
# know the column -- 0.9.9, after a rollback by images alone -- leaves it out of
# its inserts, so the database has to supply the value. This sets a column
# default and nothing else: no row is rewritten.


class Migration(migrations.Migration):
    dependencies = [
        ("ext", "0040_checklist_due_date_source"),
    ]

    operations = [
        migrations.AlterField(
            model_name="workshopchecklistorigin",
            name="due_date_source",
            field=models.CharField(
                choices=[("system", "Set by the checklist"), ("manual", "Set by hand")],
                db_default="manual",
                default="manual",
                max_length=10,
            ),
        ),
    ]
