import django.db.models.deletion
import doc_management.models
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0158_legal_instruments_as_applied_controls'),
        ('doc_management', '0013_seed_document_blueprints'),
    ]

    operations = [
        migrations.CreateModel(
            name='RequirementCoverageChecklist',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Created at')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Updated at')),
                ('is_published', models.BooleanField(default=False, verbose_name='published')),
                ('items', models.JSONField(blank=True, default=dict, validators=[doc_management.models.validate_locale_lists], verbose_name='Items')),
                ('requirement', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='coverage_checklist', to='core.requirementnode', verbose_name='Requirement')),
            ],
            options={
                'verbose_name': 'Requirement coverage checklist',
                'verbose_name_plural': 'Requirement coverage checklists',
            },
        ),
    ]
