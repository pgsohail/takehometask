from __future__ import annotations

import logging
from typing import Any

from src.database.models import ChangeType

log = logging.getLogger(__name__)

# I classify changes so downstream consumers know how serious each update is
_AMEND_KEYWORDS  = ("amend", "substitut", "replac", "insert", "repeal")
_COMM_KEYWORDS   = ("in force", "commenc", "appointed day")
_CORR_KEYWORDS   = ("correct", "erratum", "corrigend")


def classify_change(description: str | None) -> ChangeType:
    d = (description or "").lower()
    if any(k in d for k in _AMEND_KEYWORDS):
        return ChangeType.amendment
    if any(k in d for k in _COMM_KEYWORDS):
        return ChangeType.commencement
    if any(k in d for k in _CORR_KEYWORDS):
        return ChangeType.correction
    return ChangeType.unknown


def diff_metadata(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    changed_fields: dict[str, dict] = {}
    all_keys = set(old) | set(new)
    for key in all_keys:
        if key in ("updated_at", "created_at", "search_vector"):
            continue
        old_val = old.get(key)
        new_val = new.get(key)
        if str(old_val) != str(new_val):
            changed_fields[key] = {"from": old_val, "to": new_val}

    return {
        "changed_fields":  changed_fields,
        "total_changes":   len(changed_fields),
        "has_significant": bool(
            changed_fields.get("title")
            or changed_fields.get("status")
            or changed_fields.get("section_count")
        ),
    }


def legislation_to_dict(leg: Any) -> dict[str, Any]:
    return {
        "title":              leg.title,
        "status":             leg.status,
        "description":        leg.description,
        "enacted_date":       str(leg.enacted_date) if leg.enacted_date else None,
        "last_updated":       str(leg.last_updated) if leg.last_updated else None,
        "in_force_from":      str(leg.in_force_from) if leg.in_force_from else None,
        "section_count":      leg.section_count,
        "has_schedules":      leg.has_schedules,
        "versions_available": leg.versions_available,
    }
