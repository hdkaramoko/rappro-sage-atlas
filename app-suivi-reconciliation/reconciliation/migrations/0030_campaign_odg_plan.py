from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("reconciliation", "0029_odg_control_indexes")]
    operations = [migrations.CreateModel(
        name="CampaignOdgPlan",
        fields=[("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("project_code", models.CharField(max_length=100)), ("data", models.JSONField()),
                ("campaign", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="odg_plans", to="reconciliation.campaign"))],
        options={"constraints": [models.UniqueConstraint(fields=("campaign", "project_code"), name="campaign_odg_plan_project")]},
    )]
