"""Exports and deletion of Kerf's own work (dino-ums notice 2026-12-05, items 8 and 9; docs/AUTH-UMS.md).

UMS exports only what it holds (people, classes). Each app exports its own work. Kerf's exports are zip files of JSON (and G-code), keyed on
UMS ids (person_id, class id): never names, emails, PINs, passwords, tokens or sign-in data. They work while the school is read-only.

- school admin: everything Kerf holds for the school;
- teacher: the classes they teach (their activities, the work handed in for them, feedback, the files made for them);
- pupil: their own files, hand-ins and feedback.

Every export is written to `audit_events` (who, what, counts). Deletion (`kerf-admin delete-person`, `delete-school`) removes everything
Kerf holds for a UMS person_id or a UMS group_id, when UMS has deleted them (UMS sends no webhooks yet), and prints counts only.
"""
from __future__ import annotations

import io
import json
import logging
import zipfile
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import utcnow
from .errors import ApiError
from .models import (Activity, ActivityWork, AuditEvent, Feedback, GcodeRow, Job, JobEvent, MachineRow, PresetRow, School, SchoolClass,
                     Workspace)

audit = logging.getLogger("kerf.audit")

#: Columns that are never exported: copies of UMS data (names) and anything about signing in.
SKIP = {"label", "join_code", "teacher_id", "name_hash", "password_hash", "pin_hash", "token_hash"}


def _plain(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat().replace("+00:00", "Z")
    return v


def _row(obj: Any, skip: Iterable[str] = ()) -> dict[str, Any]:
    leave = SKIP | set(skip)
    return {c.name: _plain(getattr(obj, c.key if hasattr(c, "key") else c.name)) for c in obj.__table__.columns if c.name not in leave}


def _zip(files: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content if isinstance(content, str) else json.dumps(content, indent=1, sort_keys=True, default=str))
    return buf.getvalue()


def _jobs(s: Session, jobs: list[Job]) -> dict[str, Any]:
    ids = [j.id for j in jobs]
    events = list(s.scalars(select(JobEvent).where(JobEvent.job_id.in_(ids)).order_by(JobEvent.id))) if ids else []
    gcode = list(s.scalars(select(GcodeRow).where(GcodeRow.job_id.in_(ids)))) if ids else []
    out: dict[str, Any] = {"files.json": [_row(j) for j in jobs], "file-history.json": [_row(e) for e in events]}
    for g in gcode:
        out[f"gcode/{g.job_id}{'-' + g.station if g.station else ''}.gcode"] = g.text
    return out


def _record(s: Session, who, scope: str, counts: dict[str, int]) -> None:
    s.add(AuditEvent(school_id=who.school, actor_id=who.id, action="export", subject_id=scope, detail=counts))
    audit.info("export school=%s by=%s scope=%s %s", who.school, who.id, scope, " ".join(f"{k}={v}" for k, v in counts.items()))


def _readme(scope: str, who) -> str:
    return (f"Kerf export ({scope}) made {utcnow().isoformat()[:19]}Z for school {who.school}.\n"
            "People and classes are UMS ids (person_id, class id): names stay in the school account (UMS), which has its own export.\n"
            "files.json: designs (shapes in millimetres); file-history.json: what happened to each file; gcode/: what was cut.\n")


def school_export(s: Session, who) -> bytes:
    """A school admin: everything Kerf holds for the school."""
    if not who.is_admin:
        raise ApiError(403, "forbidden", "Only your school's Kerf admin can export the whole school.")
    sch = who.school
    school = s.get(School, sch)
    classes = list(s.scalars(select(SchoolClass).where(SchoolClass.school_id == sch)))
    codes = [c.code for c in classes]
    acts = list(s.scalars(select(Activity).where(Activity.class_code.in_(codes)))) if codes else []
    aids = [a.id for a in acts]
    work = list(s.scalars(select(ActivityWork).where(ActivityWork.activity_id.in_(aids)))) if aids else []
    fb = list(s.scalars(select(Feedback).where(Feedback.activity_id.in_(aids)))) if aids else []
    jobs = list(s.scalars(select(Job).where(Job.school_id == sch).order_by(Job.created_at)))
    lasers = list(s.scalars(select(MachineRow).where(MachineRow.school_id == sch)))
    mats = list(s.scalars(select(PresetRow).where(PresetRow.school_id == sch)))
    files = {"README.txt": _readme("school", who),
             "school.json": {"id": sch, "umsGroupId": school.ums_group_id if school else None, "autoApprove": school.auto_approve if school else None},
             "classes.json": [_row(c) for c in classes], "activities.json": [_row(a) for a in acts], "hand-ins.json": [_row(w) for w in work],
             "feedback.json": [_row(f) for f in fb], "lasers.json": [_row(m) for m in lasers], "materials.json": [_row(p) for p in mats],
             **_jobs(s, jobs)}
    _record(s, who, "school", {"classes": len(classes), "activities": len(acts), "files": len(jobs), "lasers": len(lasers), "materials": len(mats)})
    return _zip(files)


def teacher_export(s: Session, who) -> bytes:
    """A teacher: only the classes they teach (from their context token), with their activities, hand-ins, feedback and files."""
    from .services_umsclasses import is_ums_class, teaches

    if not who.is_teacher:
        raise ApiError(403, "forbidden", "This is for teachers.")
    classes = [c for c in s.scalars(select(SchoolClass).where(SchoolClass.school_id == who.school))
               if (teaches(s, who, c) if is_ums_class(c) else (c.teacher_id in (None, who.id) or who.is_admin))]
    codes = [c.code for c in classes]
    acts = list(s.scalars(select(Activity).where(Activity.class_code.in_(codes)))) if codes else []
    aids = [a.id for a in acts]
    work = list(s.scalars(select(ActivityWork).where(ActivityWork.activity_id.in_(aids)))) if aids else []
    fb = list(s.scalars(select(Feedback).where(Feedback.activity_id.in_(aids)))) if aids else []
    jobs = list(s.scalars(select(Job).where(Job.school_id == who.school, Job.activity_id.in_(aids)).order_by(Job.created_at))) if aids else []
    files = {"README.txt": _readme("my classes", who), "classes.json": [_row(c) for c in classes], "activities.json": [_row(a) for a in acts],
             "hand-ins.json": [_row(w) for w in work], "feedback.json": [_row(f) for f in fb], **_jobs(s, jobs)}
    _record(s, who, "teacher", {"classes": len(classes), "activities": len(acts), "files": len(jobs)})
    return _zip(files)


def pupil_export(s: Session, who) -> bytes:
    """A pupil: their own files, hand-ins and feedback."""
    jobs = list(s.scalars(select(Job).where(Job.pupil_id == who.id, Job.school_id == who.school).order_by(Job.created_at)))
    work = list(s.scalars(select(ActivityWork).where(ActivityWork.pupil_id == who.id)))
    fb = list(s.scalars(select(Feedback).where(Feedback.pupil_id == who.id)))
    files = {"README.txt": _readme("my work", who), "hand-ins.json": [_row(w) for w in work], "feedback.json": [_row(f) for f in fb], **_jobs(s, jobs)}
    _record(s, who, "pupil", {"files": len(jobs), "handIns": len(work), "feedback": len(fb)})
    return _zip(files)


def person_export(s: Session, person_id: str, out_dir: str) -> str:
    """kerf-admin ums-migrate --export-unmatched: everything one person made, as a zip in out_dir (named by their Kerf ID, never a name).
    Nothing is changed or deleted."""
    import os
    import re as _re

    jobs = list(s.scalars(select(Job).where(Job.pupil_id == person_id).order_by(Job.created_at)))
    work = list(s.scalars(select(ActivityWork).where(ActivityWork.pupil_id == person_id)))
    fb = list(s.scalars(select(Feedback).where(Feedback.pupil_id == person_id)))
    files = {"README.txt": f"Kerf export of the work of Kerf person {person_id}, who had no UMS account when Kerf moved to UMS sign-in.\n"
                           "files.json: designs (shapes in millimetres); file-history.json: what happened to each file; gcode/: what was cut.\n",
             "hand-ins.json": [_row(w) for w in work], "feedback.json": [_row(f) for f in fb], **_jobs(s, jobs)}
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "kerf-" + _re.sub(r"[^A-Za-z0-9_.-]", "_", person_id) + ".zip")
    with open(path, "wb") as f:
        f.write(_zip(files))
    audit.info("export unmatched person=%s files=%d handIns=%d", person_id, len(jobs), len(work))
    return path


# ---------------------------------------------------------------- deletion (kerf-admin)

def _delete_jobs(s: Session, job_ids: list[str]) -> None:
    if job_ids:
        s.execute(sql_delete(GcodeRow).where(GcodeRow.job_id.in_(job_ids)))
        s.execute(sql_delete(JobEvent).where(JobEvent.job_id.in_(job_ids)))
        s.execute(sql_delete(Job).where(Job.id.in_(job_ids)))


def _count(s: Session, q) -> int:
    return int(s.scalar(select(func.count()).select_from(q.subquery())) or 0)


def delete_person(s: Session, person_id: str, apply: bool) -> dict[str, int]:
    """Everything Kerf holds for one UMS person_id, in any school: files (with G-code and history), hand-ins, feedback about them,
    open tabs, sign-in sessions and tokens, and Kerf's leftover account rows. Their name in the old `people` table goes too.
    Refused while one of their files is on a laser."""
    from .models import GroupMember, Identity, JoinRequest, Person, Pupil, StaffAccount, Token, UmsSession

    job_ids = list(s.scalars(select(Job.id).where(Job.pupil_id == person_id)))
    if apply and s.scalar(select(func.count()).select_from(Job).where(Job.id.in_(job_ids), Job.status.in_(("assigned", "running")))):
        raise ApiError(409, "in_use", "One of this person's files is on a laser right now. Try again when it has finished.")
    counts = {"files": len(job_ids),
              "handIns": _count(s, select(ActivityWork).where(ActivityWork.pupil_id == person_id)),
              "feedback": _count(s, select(Feedback).where(Feedback.pupil_id == person_id)),
              "tabs": _count(s, select(Workspace).where(Workspace.user_id == person_id)),
              "sessions": _count(s, select(UmsSession).where(UmsSession.person_id == person_id)) + _count(s, select(Token).where(Token.subject_id == person_id)),
              "accounts": _count(s, select(Pupil).where(Pupil.pupil_id == person_id)) + _count(s, select(StaffAccount).where(StaffAccount.person_id == person_id))
              + _count(s, select(Identity).where(Identity.person_id == person_id)) + _count(s, select(Person).where(Person.person_id == person_id))}
    if not apply:
        return counts
    _delete_jobs(s, job_ids)
    for model, col in ((ActivityWork, ActivityWork.pupil_id), (Feedback, Feedback.pupil_id), (Workspace, Workspace.user_id),
                       (UmsSession, UmsSession.person_id), (Token, Token.subject_id), (GroupMember, GroupMember.pupil_id),
                       (JoinRequest, JoinRequest.pupil_id), (Identity, Identity.person_id), (Person, Person.person_id),
                       (StaffAccount, StaffAccount.person_id), (Pupil, Pupil.pupil_id)):
        s.execute(sql_delete(model).where(col == person_id))
    s.add(AuditEvent(school_id=None, actor_id="kerf-admin", action="person_deleted", subject_id=person_id, detail=counts))
    audit.info("person_deleted person=%s %s", person_id, " ".join(f"{k}={v}" for k, v in counts.items()))
    return counts


def delete_school(s: Session, group_id: str | None, apply: bool, school_id: str | None = None) -> dict[str, Any]:
    """Everything Kerf holds for the school linked to this UMS group_id: the whole Kerf school. Refused while a file is on a laser.
    `school_id` instead names a school that was never linked to UMS (a test or stray sign-up), so it can go before drop-copies."""
    from .models import (GroupMember, Identity, JoinRequest, Person, Pupil, SignInLink, StaffAccount, Token, UmsSession)

    if (group_id is None) == (school_id is None):
        raise ApiError(422, "invalid", "Give either a UMS group_id or --school SCHOOL_ID.")
    if school_id is not None:
        school = s.get(School, school_id)
        if school is None:
            raise ApiError(404, "not_found", f"There is no school '{school_id}'.")
        if school.ums_group_id:
            raise ApiError(409, "linked", "That school is linked to UMS: delete it by its UMS group_id once UMS has deleted the group.")
    else:
        school = s.scalar(select(School).where(School.ums_group_id == group_id))
    if school is None:
        raise ApiError(404, "not_found", "No Kerf school is linked to that UMS group.")
    sid = school.id
    job_ids = list(s.scalars(select(Job.id).where(Job.school_id == sid)))
    codes = list(s.scalars(select(SchoolClass.code).where(SchoolClass.school_id == sid)))
    aids = list(s.scalars(select(Activity.id).where(Activity.class_code.in_(codes)))) if codes else []
    if apply and s.scalar(select(func.count()).select_from(Job).where(Job.school_id == sid, Job.status.in_(("assigned", "running")))):
        raise ApiError(409, "in_use", "A file is on a laser right now. Try again when it has finished.")
    counts = {"school": sid, "files": len(job_ids), "classes": len(codes), "activities": len(aids),
              "lasers": _count(s, select(MachineRow).where(MachineRow.school_id == sid)),
              "materials": _count(s, select(PresetRow).where(PresetRow.school_id == sid))}
    if not apply:
        return counts
    _delete_jobs(s, job_ids)
    if aids:
        s.execute(sql_delete(ActivityWork).where(ActivityWork.activity_id.in_(aids)))
        s.execute(sql_delete(Feedback).where(Feedback.activity_id.in_(aids)))
        s.execute(sql_delete(Activity).where(Activity.id.in_(aids)))
    pupils = list(s.scalars(select(Pupil.pupil_id).join(GroupMember, GroupMember.pupil_id == Pupil.pupil_id).where(GroupMember.class_code.in_(codes)))) if codes else []
    if codes:
        s.execute(sql_delete(GroupMember).where(GroupMember.class_code.in_(codes)))
    if pupils:
        s.execute(sql_delete(Pupil).where(Pupil.pupil_id.in_(pupils)))
    for model, col in ((SchoolClass, SchoolClass.school_id), (MachineRow, MachineRow.school_id), (PresetRow, PresetRow.school_id),
                       (Workspace, Workspace.school_id), (Token, Token.school_id), (UmsSession, UmsSession.school_id),
                       (JoinRequest, JoinRequest.school_id), (Identity, Identity.school_id), (Person, Person.school_id),
                       (StaffAccount, StaffAccount.school_id), (SignInLink, SignInLink.school_id)):
        s.execute(sql_delete(model).where(col == sid))
    s.execute(sql_delete(AuditEvent).where(AuditEvent.school_id == sid))
    s.delete(school)
    s.add(AuditEvent(school_id=None, actor_id="kerf-admin", action="school_deleted", subject_id=sid, detail={k: v for k, v in counts.items() if k != "school"}))
    audit.info("school_deleted school=%s files=%s classes=%s", sid, counts["files"], counts["classes"])
    return counts
