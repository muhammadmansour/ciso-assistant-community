from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0158_legal_instruments_as_applied_controls"),
        ("doc_management", "0020_session_scope"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentcontainer",
            name="evidence",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="source_document",
                to="core.evidence",
                verbose_name="Evidence",
            ),
        ),
    ]
