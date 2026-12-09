from django.db import migrations

# Seeded the blueprint tables from YAML. Those tables are dropped in 0015: the
# drafting configs are now read from doc_management/blueprints/*.yaml directly,
# so there is nothing left to seed.


class Migration(migrations.Migration):
    dependencies = [("doc_management", "0012_document_blueprints")]

    operations = []
