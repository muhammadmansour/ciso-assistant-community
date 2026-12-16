import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0162_tasktemplate_filtering_labels"),
    ]

    operations = [
        migrations.AddField(
            model_name="finding",
            name="incident",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="findings",
                to="core.incident",
                verbose_name="Incident",
            ),
        ),
    ]
