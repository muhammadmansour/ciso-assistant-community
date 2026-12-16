from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0158_legal_instruments_as_applied_controls"),
    ]

    operations = [
        migrations.AddField(
            model_name="tasktemplate",
            name="incidents",
            field=models.ManyToManyField(
                blank=True,
                help_text="Incidents the task responds to, e.g. a corrective action",
                related_name="task_templates",
                to="core.incident",
                verbose_name="Incidents",
            ),
        ),
    ]
