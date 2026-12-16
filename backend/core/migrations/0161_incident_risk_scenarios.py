from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0160_tasknode_review"),
    ]

    operations = [
        migrations.AddField(
            model_name="incident",
            name="risk_scenarios",
            field=models.ManyToManyField(
                blank=True,
                help_text="Risk scenarios this incident relates to (e.g. a risk that materialised)",
                related_name="incidents",
                to="core.riskscenario",
                verbose_name="Risk scenarios",
            ),
        ),
    ]
