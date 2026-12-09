from django.db import migrations, models


def _template_markdown(name, data):
    """RequirementDocumentTemplate.data (strings or {title, description}) as
    Markdown headings, the shape of a DocumentTemplate's content."""
    lines = [f"# {name}", ""]
    for entry in data if isinstance(data, list) else []:
        if isinstance(entry, dict):
            title = entry.get("title") or entry.get("name") or entry.get("heading") or ""
            detail = entry.get("description") or entry.get("content") or ""
        else:
            title, detail = str(entry), ""
        if not title:
            continue
        lines += [f"## {title}", ""]
        if detail:
            lines += [detail, ""]
    return "\n".join(lines).strip() + "\n"


def forwards(apps, schema_editor):
    """Move each requirement document template into a DocumentTemplate linked to
    its requirement, and keep each draft context's blueprint as a key."""
    RequirementDocumentTemplate = apps.get_model("doc_management", "RequirementDocumentTemplate")
    DocumentTemplate = apps.get_model("doc_management", "DocumentTemplate")
    DocumentDraftContext = apps.get_model("doc_management", "DocumentDraftContext")
    Folder = apps.get_model("iam", "Folder")

    for ctx in DocumentDraftContext.objects.exclude(blueprint=None).select_related("blueprint"):
        ctx.blueprint_key = ctx.blueprint.key
        ctx.save(update_fields=["blueprint_key"])

    root = Folder.objects.filter(content_type="GL").first()
    for old in RequirementDocumentTemplate.objects.select_related("requirement"):
        ref = f"requirement-{old.requirement.ref_id or old.requirement_id}"[:100]
        template, _ = DocumentTemplate.objects.get_or_create(
            ref_id=ref,
            locale="en",
            defaults={
                "name": old.name,
                "document_type": "procedure",
                "content": _template_markdown(old.name, old.data),
                "folder": root,
            },
        )
        template.requirements.add(old.requirement_id)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0158_legal_instruments_as_applied_controls"),
        ("doc_management", "0014_requirement_coverage_checklist"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentdraftcontext",
            name="blueprint_key",
            field=models.CharField(blank=True, default="", max_length=50),
        ),
        migrations.AddField(
            model_name="documenttemplate",
            name="requirements",
            field=models.ManyToManyField(
                blank=True,
                related_name="document_templates",
                to="core.requirementnode",
                verbose_name="Requirements",
            ),
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RemoveField(model_name="documentdraftcontext", name="blueprint"),
        migrations.RemoveConstraint(
            model_name="blueprintpanel", name="unique_blueprint_panel_kind"
        ),
        migrations.RemoveConstraint(
            model_name="blueprintsection", name="unique_blueprint_section_key"
        ),
        migrations.RemoveField(model_name="blueprintpanel", name="blueprint"),
        migrations.RemoveField(model_name="blueprintsection", name="blueprint"),
        migrations.DeleteModel(name="RequirementDocumentTemplate"),
        migrations.DeleteModel(name="BlueprintPanel"),
        migrations.DeleteModel(name="BlueprintSection"),
        migrations.DeleteModel(name="DocumentBlueprint"),
    ]
