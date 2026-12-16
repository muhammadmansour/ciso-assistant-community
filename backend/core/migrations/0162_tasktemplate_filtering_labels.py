from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0161_incident_risk_scenarios"),
    ]

    operations = [
        migrations.AddField(
            model_name="tasktemplate",
            name="filtering_labels",
            field=models.ManyToManyField(
                blank=True, to="core.filteringlabel", verbose_name="Labels"
            ),
        ),
    ]
