"""Exports of Kerf's own work (services_exports.py). They work while a school is read-only."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from .. import services_exports as ex
from ..db import utcnow
from ..deps import get_session
from ..security import Principal, require

router = APIRouter(tags=["exports"])


def _zip(data: bytes, what: str) -> Response:
    name = f"kerf-{what}-{utcnow().strftime('%Y-%m-%d')}.zip"
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/exports/school")
def export_school(who: Principal = Depends(require("admin")), s: Session = Depends(get_session)):
    """School admin: everything Kerf holds for the school, as a zip (UMS ids only, no names)."""
    return _zip(ex.school_export(s, who), "school")


@router.get("/exports/classes")
def export_classes(who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """Teacher: the classes they teach, with activities, hand-ins, feedback and the files made for them."""
    return _zip(ex.teacher_export(s, who), "my-classes")


@router.get("/exports/me")
def export_me(who: Principal = Depends(require("pupil")), s: Session = Depends(get_session)):
    """Anyone signed in: their own files, hand-ins and feedback."""
    return _zip(ex.pupil_export(s, who), "my-work")
