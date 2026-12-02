"""Catalogue of our message templates (templates/hotel_templates.json)."""

import json
from functools import lru_cache
from pathlib import Path

from apps.settings.errors import ValidationErrorApp

TEMPLATES_FILE = Path(__file__).resolve().parents[2] / "templates" / "hotel_templates.json"
# Meta's own sample template; not in our file but always available on a test WABA
BUILTIN = {"hello_world": {"category": "UTILITY", "language": "en_US", "param_count": 0}}


@lru_cache
def load_templates() -> list[dict]:
    return json.loads(TEMPLATES_FILE.read_text(encoding="utf-8"))


def _param_count(template: dict) -> int:
    for component in template.get("components", []):
        if component["type"] == "BODY":
            return len(component.get("example", {}).get("body_text", [[]])[0])
    return 0


def get_template_meta(name: str) -> dict:
    if name in BUILTIN:
        return BUILTIN[name]
    for template in load_templates():
        if template["name"] == name:
            return {
                "category": template["category"],
                "language": template["language"],
                "param_count": _param_count(template),
            }
    raise ValidationErrorApp(f"Unknown template '{name}'", data={"field": "name"})
