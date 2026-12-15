from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("reconciliation", "0037_retention_write_gate")]
    operations = [migrations.AddField(
        model_name="campaigninventory", name="jdd_source",
        field=models.JSONField(default=dict, editable=False),
    )]
