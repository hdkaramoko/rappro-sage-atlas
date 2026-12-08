from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("reconciliation", "0030_campaign_odg_plan")]
    operations = [migrations.AddIndex(
        model_name="campaigninventory",
        index=models.Index(fields=("campaign", "project_code", "present"), name="atlas_campaign_project_idx"),
    )]
