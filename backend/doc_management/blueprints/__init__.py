"""Drafting configs: what the drafting page shows for each kind of document.

One YAML file per kind, read as-is (no database tables). ``evidence`` is the
requirement evidence document; the others are keyed by document type
(``policy``, ``procedure``, ...) and give the side section's predefined data
when a template of that type is picked.

A panel is one of:
- ``outline``: the draft's headings;
- ``coverage_checklist``: "What this document should cover", written by the AI
  from the requirements (see coverage_prompt.py);
- ``checklist``: a fixed list of items, given in the file.
"""

from functools import lru_cache
from pathlib import Path

import yaml

BLUEPRINT_DIR = Path(__file__).resolve().parent

PANEL_KINDS = ("outline", "coverage_checklist", "checklist")


def load_files(directory: Path = BLUEPRINT_DIR) -> list[dict]:
    out = []
    for path in sorted(directory.glob("*.yaml")):
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not isinstance(data, dict) or not data.get("key"):
            raise ValueError(f"{path.name}: a drafting config needs a 'key'")
        for panel in data.get("panels") or []:
            if panel.get("kind") not in PANEL_KINDS:
                raise ValueError(f"{path.name}: unknown panel kind {panel.get('kind')!r}")
        out.append(data)
    return sorted(out, key=lambda d: (d.get("order", 0), d["key"]))


@lru_cache(maxsize=1)
def _configs() -> tuple[dict, ...]:
    return tuple(load_files())


def _texts(entry: dict, fields: tuple[str, ...]) -> dict:
    """English from the entry itself, other locales from ``ar: {title: ...}``
    (or ``translations: {ar: {...}}``)."""
    out = {f: {"en": entry.get(f, "")} for f in fields}
    extra = dict(entry.get("translations") or {})
    extra.update({k: v for k, v in entry.items() if len(k) == 2 and isinstance(v, dict)})
    for locale, values in extra.items():
        for f in fields:
            if values.get(f):
                out[f][locale] = values[f]
    return out


def serialize(data: dict) -> dict:
    """A config as the drafting page reads it, with every locale's text."""
    return {
        "key": data["key"],
        **_texts(data, ("name", "description")),
        "document_type": data.get("document_type", "other"),
        "starts_from": data.get("starts_from", "none"),
        "default_template_ref": data.get("default_template_ref", ""),
        "is_workflow": bool(data.get("is_workflow", False)),
        "sections": [
            {
                "key": s["key"],
                "kind": s.get("kind", "text"),
                "required": s.get("required", True),
                "skip_with_template": s.get("skip_with_template", False),
                **_texts(s, ("title", "guidance")),
            }
            for s in data.get("sections") or []
        ],
        "panels": [
            {
                "kind": p["kind"],
                "generator": p.get("generator", "none"),
                "prompt_key": p.get("prompt_key", ""),
                **_texts(p, ("title",)),
                "items": [
                    {"text": {"en": i.get("en", ""), **({"ar": i["ar"]} if i.get("ar") else {})}}
                    for i in p.get("items") or []
                ],
            }
            for p in data.get("panels") or []
        ],
    }


def get(key: str) -> dict | None:
    data = next((d for d in _configs() if d["key"] == key and d.get("enabled", True)), None)
    return serialize(data) if data else None


def all_configs() -> list[dict]:
    return [serialize(d) for d in _configs() if d.get("enabled", True)]
