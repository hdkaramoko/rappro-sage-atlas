from django.db import migrations, models
import django.db.models.deletion


def install_gate(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute(
            "CREATE TRIGGER retention_write_gate BEFORE INSERT OR UPDATE OR DELETE ON reconciliation_campaignmatrixproject FOR EACH STATEMENT EXECUTE FUNCTION public.reconciliation_retention_gate()"
        )


def uninstall_gate(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute("DROP TRIGGER retention_write_gate ON reconciliation_campaignmatrixproject")


class Migration(migrations.Migration):
    dependencies = [("reconciliation", "0038_campaigninventory_jdd_source")]
    operations = [
        migrations.CreateModel(
            name="CampaignMatrixProject",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("project_code", models.CharField(max_length=100)),
                (
                    "campaign",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="matrix_projects",
                        to="reconciliation.campaign",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("campaign", "project_code"), name="campaign_matrix_project"
                    )
                ]
            },
        ),
        migrations.RunPython(install_gate, uninstall_gate),
    ]
