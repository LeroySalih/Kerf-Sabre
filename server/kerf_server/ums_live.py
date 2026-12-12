"""Names Kerf shows but never stores: school (UMS group) names and UMS class names, held in memory only.

They are filled from UMS answers Kerf reads anyway (the group list at sign-in, `GET /v1/me/classes` at sign-in, renewal and on the
Classes page, a class's members) and live until the server restarts. Nothing here is written to the database, a file or the
browser (docs/AUTH-UMS.md, "No shadow copies"). A name Kerf has not seen yet is None: screens show the id instead.
"""
from __future__ import annotations

from typing import Any, Iterable

#: UMS group id -> school name
SCHOOL_NAMES: dict[str, str] = {}
#: UMS class id -> class name
CLASS_NAMES: dict[str, str] = {}


def note_school(group_id: str | None, name: Any) -> None:
    if group_id and isinstance(name, str) and name.strip():
        SCHOOL_NAMES[group_id] = name.strip()[:128]


def note_classes(classes: Iterable[dict[str, Any]] | None) -> None:
    for c in classes or []:
        if isinstance(c, dict) and c.get("id"):
            name = c.get("name") or c.get("code")
            if isinstance(name, str) and name.strip():
                CLASS_NAMES[c["id"]] = name.strip()[:128]


def school_name(row: Any) -> str | None:
    return SCHOOL_NAMES.get(row.ums_group_id) if row is not None and getattr(row, "ums_group_id", None) else None


def class_name(c: Any) -> str | None:
    return CLASS_NAMES.get(c.source_id) if c is not None and c.source == "ums" and c.source_id else None
