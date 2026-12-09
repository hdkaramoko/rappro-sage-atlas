from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("reconciliation", "0031_atlas_campaign_project_index")]
    # Les montants historiques sont déjà les montants entiers réservés : aucun
    # recalcul ni changement de précision ou de source n'est nécessaire.
    operations = [
        migrations.RemoveConstraint(model_name="manualallocation", name="one_active_manual_entry"),
        migrations.AddConstraint(model_name="manualallocation", constraint=models.UniqueConstraint(
            fields=("link", "entry"), condition=models.Q(active=True), name="one_active_link_entry")),
    ]
