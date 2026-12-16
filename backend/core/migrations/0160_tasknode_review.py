import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0159_tasktemplate_incidents"),
    ]

    operations = [
        migrations.AddField(
            model_name="tasknode",
            name="review_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("awaiting_review", "Awaiting review"),
                    ("accepted", "Accepted"),
                    ("returned", "Returned"),
                ],
                max_length=20,
                null=True,
                verbose_name="Review status",
            ),
        ),
        migrations.AddField(
            model_name="tasknode",
            name="review_comment",
            field=models.TextField(blank=True, null=True, verbose_name="Review comment"),
        ),
        migrations.AddField(
            model_name="tasknode",
            name="reviewed_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="reviewed_task_nodes",
                to="core.actor",
                verbose_name="Reviewed by",
            ),
        ),
        migrations.AddField(
            model_name="tasknode",
            name="reviewed_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="Reviewed at"),
        ),
    ]
