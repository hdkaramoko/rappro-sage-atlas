"""Préserve les codes budgétaires hiérarchiques sans plafond arbitraire."""
from django.db import migrations, models
from importlib import import_module


def restore_revision(apps, schema_editor):
    import_module("reconciliation.migrations.0017_restore_import_revision_triggers").restore_revision(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [("reconciliation", "0042_remove_exportrequest_export_state_matches_slot_and_more")]
    operations = [
        migrations.RunPython(migrations.RunPython.noop, restore_revision),
        migrations.AlterField(
            model_name="reconciliationtransaction", name="budget_line_code",
            field=models.TextField("code ligne budgétaire", blank=True),
        ),
        migrations.RunPython(restore_revision, migrations.RunPython.noop),
    ]
