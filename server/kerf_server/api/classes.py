"""Teacher-side class management: classes, pupil IDs and PINs."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import services_classes as sc
from .. import services_umsclasses as uc
from ..deps import get_session
from ..errors import ApiError
from ..models import SchoolClass
from ..security import Principal, require

router = APIRouter(tags=["classes"])


def who_teacher(who: Principal) -> str | None:
    """The teacher ID that limits which classes are visible. An admin is not limited to their own classes (only to their school)."""
    return None if who.is_admin else who.id


def _ums_class(s: Session, who: Principal, code: str) -> SchoolClass | None:
    """The UMS class behind this code if it is one (404 unless this person teaches it or is a school admin), else None."""
    c = s.get(SchoolClass, sc.norm_code(code))
    return uc.ums_row(s, who, code) if uc.is_ums_class(c) else None


@router.get("/classes")
def list_classes(request: Request, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session), archived: bool = False):
    """A teacher's own classes and any shared (unowned) ones in the school. An admin sees every class in the school.
    Archived groups are left out unless `?archived=true` (then only they are listed).

    In a school linked to UMS the classes come from UMS (`source: "ums"`, `pupilCount: null`), plus any of Kerf's own groups from
    before the link that have not been linked to a UMS class yet."""
    from .. import services_joinrequests as jr

    counts, waiting = sc.member_counts(s), jr.pending_counts(s, who.school)
    q = select(SchoolClass).where(SchoolClass.school_id == who.school, SchoolClass.source.is_distinct_from(uc.SOURCE)).order_by(SchoolClass.code)
    if not who.is_admin:
        q = q.where((SchoolClass.teacher_id == who.id) | SchoolClass.teacher_id.is_(None))
    rows = list(s.scalars(q))
    if uc.is_ums_school(s, who.school):
        rows += uc.class_list(s, uc.rosters_of(request), who)
    rows = [c for c in rows if bool(c.archived) == (archived is True)]
    joins = uc.join_info(uc.rosters_of(request), who)
    out = []
    for c in sorted(rows, key=lambda c: c.code):
        info = sc.class_info(s, c, None if uc.is_ums_class(c) else counts.get(c.code, 0), waiting.get(c.code, 0))
        if uc.is_ums_class(c):  # the teacher's UMS join code and link, for pupils to join the class in UMS
            j = joins.get(c.source_id or "", {})
            info.update(joinCode=j.get("join_code"), joinLink=j.get("join_link"), joinRequests=None)
        out.append(info)
    return out


def _opt_text(body: dict[str, Any], key: str) -> str | None:
    v = body.get(key)
    if v is not None and not isinstance(v, str):
        raise ApiError(422, "invalid", f"{key} is text.")
    return v


@router.post("/classes", status_code=201)
def create_class(request: Request, body: dict[str, Any] = Body(...), who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """`{code?, joinCode?, label?, requireApproval?}`. Leave `code` out and Kerf makes one; `joinCode` defaults to the code."""
    req = body.get("requireApproval", True)
    if not isinstance(req, bool):
        raise ApiError(422, "invalid", "requireApproval is true or false.")
    if uc.is_ums_school(s, who.school):  # made in UMS (POST /v1/classes) as this teacher, then linked here
        return uc.create_class(s, uc.rosters_of(request), who, _opt_text(body, "label") or _opt_text(body, "code"), req)
    c = sc.create_class(s, _opt_text(body, "code"), _opt_text(body, "label"), who.id, req, school=who.school, join_code=_opt_text(body, "joinCode"))
    return sc.class_info(s, c, 0)


@router.put("/classes/{code}")
def update_class(code: str, body: dict[str, Any] = Body(...), who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """Change a group's label (e.g. moving up a year), its join code, whether its files need a teacher's approval, or archive it
    (`archived: true`) / bring it back. Files already waiting are not affected."""
    req, archived = body.get("requireApproval"), body.get("archived")
    if (req is not None and not isinstance(req, bool)) or (archived is not None and not isinstance(archived, bool)):
        raise ApiError(422, "invalid", "requireApproval and archived are true or false.")
    laser = body.get("laser")
    if laser is not None and (not isinstance(laser, bool) or not who.is_admin):
        raise ApiError(422 if not isinstance(laser, bool) else 403, "invalid" if not isinstance(laser, bool) else "forbidden",
                       "laser is true or false." if not isinstance(laser, bool) else "Only a school admin picks the laser groups.")
    ums = _ums_class(s, who, code)
    c = sc.update_class(s, code, None if ums is not None else who_teacher(who), _opt_text(body, "label"), req, who.school,
                        join_code=_opt_text(body, "joinCode"), archived=archived)
    if laser is not None:
        sc.set_laser(s, c, laser)
    return sc.class_info(s, c, None if ums is not None else len(sc.member_ids(s, c.code)))


@router.get("/classes/{code}/pupils")
def pupils(code: str, request: Request, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """The class's pupils. A UMS class's come from UMS (`pupilId` = UMS person_id, `pupilCode` = their pupil ID on their card)."""
    ums = _ums_class(s, who, code)
    if ums is not None:
        return uc.pupils(s, uc.rosters_of(request), who, ums)
    return sc.class_pupils(s, code, who_teacher(who), who.school)


@router.post("/classes/{code}/pupils", status_code=201)
def add_pupils(code: str, request: Request, body: dict[str, Any] = Body(...), who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """`{pupilIds: [ID]}` and/or `{pupils: [{id?, name?}]}` and/or `{generate: N}` (Kerf makes the IDs). New pupils' two-word
    passwords are in the answer, once."""
    ids, entries, generate = body.get("pupilIds"), body.get("pupils"), body.get("generate", 0)
    if ids is not None and (not isinstance(ids, list) or len(ids) > 500):
        raise ApiError(422, "invalid", "pupilIds is a list of up to 500 pupil IDs.")
    if entries is not None and (not isinstance(entries, list) or len(entries) > 500):
        raise ApiError(422, "invalid", "pupils is a list of up to 500 {id?, name?}.")
    if not isinstance(generate, int) or isinstance(generate, bool):
        raise ApiError(422, "invalid", "generate is a whole number.")
    if not ids and not entries and not generate:
        raise ApiError(422, "invalid", "Send pupilIds, pupils or generate.")
    ums = _ums_class(s, who, code)
    if ums is not None:  # new PIN pupils in UMS; their PINs come back once, for their cards
        return uc.add_pupils(s, uc.rosters_of(request), who, ums, entries or [], ids or [], generate)
    return sc.add_pupils(s, code, ids or [], who_teacher(who), who.school, entries=entries or [], generate=generate)


@router.post("/classes/{code}/passwords")
def new_passwords(code: str, request: Request, body: dict[str, Any] = Body(default={}), who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """New two-word passwords for the group's pupils (all, or `{pupilIds}`), for printing Pupil Cards. Old passwords stop working.
    For a UMS class: new UMS PINs (pupils who sign in with an email are skipped)."""
    ids = body.get("pupilIds") if isinstance(body, dict) else None
    if ids is not None and not isinstance(ids, list):
        raise ApiError(422, "invalid", "pupilIds is a list.")
    ums = _ums_class(s, who, code)
    if ums is not None:
        return uc.new_pins(s, uc.rosters_of(request), who, ums, ids)
    return sc.new_group_passwords(s, code, who_teacher(who), who.school, ids)


@router.put("/classes/{code}/pupils/{pupil_id}")
def set_pupil_name(code: str, pupil_id: str, body: dict[str, Any] = Body(...), who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """A pupil's display name (`{displayName}`; empty clears it): staff and the pupil's own card only, never logged.
    A UMS class: 409 `ums_class` (names are kept in UMS)."""
    _ums_class(s, who, code)
    return {"pupilId": pupil_id, "displayName": sc.set_display_name(s, code, pupil_id, body.get("displayName"), who_teacher(who), who.school)}


@router.delete("/classes/{code}/pupils/{pupil_id}", status_code=204)
def remove_pupil(code: str, pupil_id: str, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """A UMS class: 409 `ums_class` (who is in it is decided in UMS)."""
    _ums_class(s, who, code)
    sc.remove_pupil(s, code, pupil_id, who_teacher(who), who.school)
    return Response(status_code=204)


@router.get("/pupils/archived")
def archived(who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """The school's archived pupils (out of every group). Add one to a group to bring them back."""
    return sc.archived_pupils(s, who.school)


@router.delete("/pupils/{pupil_id}")
def delete_forever(pupil_id: str, who: Principal = Depends(require("admin")), s: Session = Depends(get_session)):
    """School admins: delete an archived pupil and everything of theirs for good. Logged."""
    return sc.delete_pupil_forever(s, who, pupil_id)


def reset_password(pupil_id: str, request: Request, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """In a school linked to UMS: a temporary password for a pupil who signs in with one. Shown once, never stored or logged; UMS
    tells the pupil at their next sign-in. `409 no_password` for a PIN pupil (give them a new PIN instead)."""
    if not uc.is_ums_school(s, who.school):
        raise ApiError(409, "ums_needed", uc.NEED_UMS)
    pw = uc.need(uc.rosters_of(request)).reset_password(who, pupil_id)
    if not pw:
        raise ApiError(409, "no_password", "This pupil signs in with a PIN, not a password. Give them a new PIN instead.")
    return {"pupilId": pupil_id, "temporaryPassword": pw}


router.add_api_route("/pupils/{pupil_id}/reset-password", reset_password, methods=["POST"])


@router.post("/pupils/{pupil_id}/reset-pin")
def reset_pin(pupil_id: str, request: Request, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """A new password for one of Kerf's own pupils, or, in a school linked to UMS, a new UMS PIN (`pupilCode`, `schoolCode` too)."""
    from ..models import Pupil

    if s.get(Pupil, pupil_id) is None and uc.is_ums_school(s, who.school):
        got = uc.need(uc.rosters_of(request)).reset_pin(who, pupil_id)
        if not got or not got.get("pin"):
            raise ApiError(409, "not_pin_pupil", "This pupil signs in with an email and password, not a PIN. They reset it themselves.")
        school_code, _, pupil_code = str(got.get("username") or "").partition(".")
        return {"pupilId": pupil_id, "password": got["pin"], "pin": got["pin"], "pupilCode": pupil_code or None, "schoolCode": school_code or None}
    password = sc.reset_pin(s, pupil_id, who_teacher(who), who.school)
    return {"pupilId": pupil_id, "password": password, "pin": password}


# ---------------------------------------------------------------- pupils ask to join a group (shared 0.2.47)

@router.post("/groups/join")
def ask_to_join(body: dict[str, Any] = Body(...), who: Principal = Depends(require("pupil")), s: Session = Depends(get_session)):
    """Pupils: ask to join a group of my school by its join code (`{groupCode}`). 201 a new request, 200 the one already waiting;
    404 no such group in my school; 409 `already_member`. A teacher who manages the group approves or declines it."""
    from .. import services_joinrequests as jr

    doc, made = jr.ask(s, who, str(body.get("groupCode") or ""))
    return JSONResponse(doc, status_code=201 if made else 200)


@router.get("/me/join-requests")
def my_join_requests(who: Principal = Depends(require("pupil")), s: Session = Depends(get_session)):
    """Pupils: my requests to join groups (newest first), with the group's code and label and whether I am waiting, in or declined."""
    from .. import services_joinrequests as jr

    return jr.mine(s, who)


@router.get("/classes/{code}/join-requests")
def join_requests(code: str, request: Request, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """Teachers who manage the group (admins: every group of the school): pupils waiting to join it. A UMS class: the pupils waiting
    in UMS (`id` = their person_id, `displayName` read from UMS for this answer only)."""
    from .. import services_joinrequests as jr

    ums = _ums_class(s, who, code)
    if ums is not None:
        return uc.join_requests(uc.rosters_of(request), who, ums)
    return jr.for_group(s, code, who_teacher(who), who.school)


def _decide(code: str, request_id: str, approve: bool, request: Request, who: Principal, s: Session):
    from .. import services_joinrequests as jr

    ums = _ums_class(s, who, code)
    if ums is not None:  # decided in UMS: the pupil joins (or not) the UMS class
        uc.need(uc.rosters_of(request)).decide_join(who, ums.source_id, request_id, approve)  # type: ignore[arg-type]
        return {"id": request_id, "pupilId": request_id, "status": "approved" if approve else "declined"}
    if not request_id.isdigit():
        raise ApiError(404, "not_found", "There is no such request for this group.")
    return jr.decide(s, who, code, int(request_id), approve, who_teacher(who))


@router.post("/classes/{code}/join-requests/{request_id}/approve")
def approve_join(code: str, request_id: str, request: Request, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """Add the pupil to the group (their account is made if Kerf has none; an archived pupil comes back). 409 `limit_reached` when full.
    A UMS class: approved in UMS."""
    return _decide(code, request_id, True, request, who, s)


@router.post("/classes/{code}/join-requests/{request_id}/decline")
def decline_join(code: str, request_id: str, request: Request, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    return _decide(code, request_id, False, request, who, s)
