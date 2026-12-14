"""Classes come from UMS (docs/AUTH-UMS.md, "Classes come from UMS").

In a school linked to UMS, classes, who teaches them and who is in them live in UMS. Kerf keeps no roster of its own for them:

- A pupil's classes are the `pupil` class ids in their context token (kept on their `UmsSession` as `classes`).
- A teacher's classes are the `teacher` class ids in theirs, with names from `GET /v1/me/classes`.
- A class's pupils come from `GET /v1/classes/{id}/members`, asked as the signed-in teacher or school admin.

A `SchoolClass` row with `source="ums"` and `source_id` = the UMS class id links a UMS class to what only Kerf has: its activities
(which point at the row's `code`), whether its files need approval, whether it is a laser group, and whether Kerf hides it
(archived). The row is made the first time Kerf sees the class, and its label follows the UMS class name.

UMS answers carry names and emails. Emails are dropped in `ums.Ums`; names are passed to staff screens only, never stored or logged.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Database
from .errors import ApiError
from .models import School, SchoolClass, UmsSession
from .security import Principal
from .ums import Ums, UmsError, Unreachable

log = logging.getLogger("kerf.ums")

CACHE_S = 60  # a class list or roster is asked of UMS at most once a minute per sign-in
SOURCE = "ums"

NEED_UMS = ("Classes in your school come from your school account. Sign out, then sign in with your school account "
            "(Sign in with DINO) to see them.")
UMS_OWNS = ("This class and its pupils are kept in your school account (UMS). Change its name, pupils and their names there; "
            "Kerf follows it.")
NO_NEW_CLASSES = "Classes in your school are made in your school account (UMS). Sign in with your school account to make one here."


def is_ums_school(s: Session, school: str | None) -> bool:
    row = s.get(School, school) if school else None
    return row is not None and row.ums_group_id is not None


def is_ums_class(c: SchoolClass | None) -> bool:
    return c is not None and c.source == SOURCE and bool(c.source_id)


def linked(s: Session, school: str | None, ums_id: str) -> SchoolClass | None:
    return s.scalar(select(SchoolClass).where(SchoolClass.school_id == school, SchoolClass.source == SOURCE, SchoolClass.source_id == ums_id))


def link(s: Session, school: str | None, ums_id: str, name: str | None = None) -> SchoolClass:
    """The Kerf row for a UMS class, made on first sight (needs approval, not a laser group). Its name stays UMS's (held in memory)."""
    from .services_classes import new_group_code
    from .ums_live import CLASS_NAMES

    if name:
        CLASS_NAMES[ums_id] = name[:128]
    row = linked(s, school, ums_id)
    if row is None:
        row = SchoolClass(code=new_group_code(s, school), school_id=school, require_approval=True, archived=False, source=SOURCE,
                          source_id=ums_id, laser=False)
        s.add(row)
        s.flush()
    return row


# ---------------------------------------------------------------- from the context token (no network)

def session_classes(s: Session, session_id: str | None) -> dict[str, Any]:
    row = s.get(UmsSession, session_id) if session_id else None
    return (row.classes if row is not None and isinstance(row.classes, dict) else None) or {"teacher": [], "pupil": []}


def uncovered_ids(s: Session, school: str | None) -> set[str]:
    """The UMS classes the school has not added to Kerf, as the school's current sign-ins saw them (session state only)."""
    out: set[str] = set()
    for cls in s.scalars(select(UmsSession.classes).where(UmsSession.school_id == school, UmsSession.stage == "active")):
        if isinstance(cls, dict) and isinstance(cls.get("uncovered"), list):
            out |= {i for i in cls["uncovered"] if isinstance(i, str)}
    return out


NOT_COVERED = "Your school hasn't added this class to Kerf."


def require_covered(s: Session, c: SchoolClass | None) -> None:
    """New activities, hand-ins and files are refused for a class the school has not added to Kerf; its old work stays readable."""
    if is_ums_class(c) and c.source_id in uncovered_ids(s, c.school_id):  # type: ignore[union-attr]
        raise ApiError(403, "class_not_covered", NOT_COVERED)


def pupil_class_ids(s: Session, pupil_id: str) -> list[str]:
    """The UMS classes in this pupil's newest active sign-in (none if they are not signed in with UMS)."""
    row = s.scalar(select(UmsSession).where(UmsSession.person_id == pupil_id, UmsSession.stage == "active", UmsSession.role == "pupil")
                   .order_by(UmsSession.created_at.desc()).limit(1))
    ids = row.classes.get("pupil") if row is not None and isinstance(row.classes, dict) else None
    return [i for i in ids if isinstance(i, str)] if isinstance(ids, list) else []


def pupil_rows(s: Session, pupil_id: str, active_only: bool = True) -> list[SchoolClass]:
    """The Kerf rows of this pupil's UMS classes (those Kerf has seen; archived ones left out unless asked for)."""
    ids = pupil_class_ids(s, pupil_id)
    if not ids:
        return []
    q = select(SchoolClass).where(SchoolClass.source == SOURCE, SchoolClass.source_id.in_(ids))
    if active_only:
        q = q.where(SchoolClass.archived.is_not(True))
    return list(s.scalars(q.order_by(SchoolClass.code)))


def unseen_class(s: Session, pupil_id: str) -> bool:
    """Is the pupil in a UMS class Kerf has no row for yet (so no setting says its files may skip approval)?"""
    ids = pupil_class_ids(s, pupil_id)
    if not ids:
        return False
    seen = set(s.scalars(select(SchoolClass.source_id).where(SchoolClass.source == SOURCE, SchoolClass.source_id.in_(ids))))
    return any(i not in seen for i in ids)


def teaches(s: Session, who: Principal, c: SchoolClass) -> bool:
    """May this person manage the UMS class? A school admin: any class of the school. A teacher: one in their context token."""
    if c.school_id != who.school or not who.is_teacher:
        return False
    if who.is_admin:
        return True
    mine = session_classes(s, who.session)
    ids = mine.get("teacher")
    if ids == "*" or (isinstance(ids, list) and c.source_id in ids):
        return True
    # a class of theirs the school has not added to Kerf: still theirs, so its old work stays readable (new work is refused)
    return isinstance(mine.get("uncovered"), list) and c.source_id in mine["uncovered"]


def ums_row(s: Session, who: Principal, code: str) -> SchoolClass:
    from .services_classes import norm_code

    c = s.get(SchoolClass, norm_code(code))
    if c is None or not is_ums_class(c) or not teaches(s, who, c):
        raise ApiError(404, "not_found", f"There is no class {norm_code(code)}.")
    return c


# ---------------------------------------------------------------- asked of UMS as the signed-in person

def _api_error(e: Exception) -> ApiError:
    """What a teacher sees when UMS cannot be reached or says no. Only the error type and code are logged."""
    if isinstance(e, Unreachable):
        log.warning("UMS could not be reached for classes: %s", e)
        return ApiError(503, "ums_unavailable", "Can't reach your school account service right now. Try again in a minute.")
    assert isinstance(e, UmsError)
    log.info("UMS refused a class request: %s", e)
    if e.status in (403, 404):
        return ApiError(404, "not_found", "There is no such class, or you do not teach it.")
    if e.status == 401:
        return ApiError(401, "unauthorized", "Your sign-in has ended. Please sign in again.")
    return ApiError(502, "ums_error", "Your school account service would not do that. Try again, or do it in DINO.")


def school_in(context_token: str) -> str | None:
    """The UMS school id of the caller's teacher or school-admin capacity, from their (already checked) context token."""
    import jwt

    try:
        caps = jwt.decode(context_token, options={"verify_signature": False}).get("caps")
    except jwt.PyJWTError:
        return None
    for c in caps if isinstance(caps, list) else []:
        if isinstance(c, dict) and c.get("r") in ("teacher", "school_admin") and isinstance(c.get("school"), str):
            return c["school"]
    return None


class Rosters:
    """Reads classes and rosters from UMS with the caller's own context token, with a one-minute cache per sign-in."""

    def __init__(self, db: Database, ums: Ums, clock=time.monotonic):
        self.db, self.ums, self.clock = db, ums, clock
        self._cache: dict[tuple, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def _context(self, who: Principal) -> str:
        if not who.session:
            raise ApiError(409, "ums_needed", NEED_UMS)
        with self.db.session() as s:
            row = s.get(UmsSession, who.session)
            ctx = self.ums.unseal(row.context_enc) if row is not None else None
        if not ctx:
            raise ApiError(401, "unauthorized", "Your sign-in has ended. Please sign in again.")
        return ctx

    def _call(self, fn, *args):
        try:
            return fn(*args)
        except (Unreachable, UmsError) as e:
            raise _api_error(e) from None

    def _cached(self, key: tuple, load):
        now = self.clock()
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and now - hit[0] < CACHE_S:
                return hit[1]
        value = load()
        with self._lock:
            if len(self._cache) > 2000:
                self._cache = {k: v for k, v in self._cache.items() if now - v[0] < CACHE_S}
            self._cache[key] = (now, value)
        return value

    def forget(self, who: Principal, ums_id: str | None = None) -> None:
        with self._lock:
            for k in [k for k in self._cache if k[1] == who.session and (ums_id is None or k[-1] == ums_id)]:
                self._cache.pop(k, None)

    def my_classes(self, who: Principal) -> list[dict[str, Any]]:
        ctx = self._context(who)
        return self._cached(("me", who.session), lambda: self._call(self.ums.my_classes, ctx))

    def members(self, who: Principal, ums_id: str) -> dict[str, Any]:
        ctx = self._context(who)
        return self._cached(("members", who.session, ums_id), lambda: self._call(self.ums.class_members, ctx, ums_id))

    def pupil_ids(self, who: Principal, ums_id: str) -> list[str]:
        return sorted(m["person_id"] for m in self.members(who, ums_id)["members"] if m.get("role") == "pupil")

    def create_pupil(self, who: Principal, ums_id: str, pupil: dict[str, Any]) -> dict[str, Any] | None:
        """One new PIN pupil (one call each, so a refused pupil does not lose the ones made before it). None: UMS said no (taken ID)."""
        ctx = self._context(who)
        try:
            rows = self.ums.create_pupils(ctx, ums_id, [pupil])
        except UmsError as e:
            if e.status in (400, 409):
                log.info("UMS did not make a pupil: %s", e)
                return None
            raise _api_error(e) from None
        except Unreachable as e:
            raise _api_error(e) from None
        finally:
            self.forget(who, ums_id)
        return rows[0] if rows else None

    def create_class(self, who: Principal, name: str) -> dict[str, Any]:
        ctx = self._context(who)
        school = school_in(ctx)
        try:
            return self._call(self.ums.create_class, ctx, name, school)
        finally:
            self.forget(who)

    def join_requests(self, who: Principal, ums_id: str) -> list[dict[str, Any]]:
        ctx = self._context(who)
        return self._call(self.ums.join_requests, ctx, ums_id)

    def decide_join(self, who: Principal, ums_id: str, person_id: str, approve: bool) -> None:
        ctx = self._context(who)
        try:
            self._call(self.ums.decide_join, ctx, ums_id, person_id, approve)
        finally:
            self.forget(who, ums_id)

    def reset_password(self, who: Principal, person_id: str) -> str | None:
        """A temporary password (shown once), or None when UMS says this pupil has no password (a PIN pupil)."""
        ctx = self._context(who)
        try:
            return self.ums.reset_password(ctx, person_id)
        except UmsError as e:
            if e.status == 409:
                return None
            raise _api_error(e) from None
        except Unreachable as e:
            raise _api_error(e) from None

    def reset_pin(self, who: Principal, person_id: str) -> dict[str, Any] | None:
        """A new PIN (`{username, pin}`), or None when the pupil signs in with an email and password instead."""
        ctx = self._context(who)
        try:
            return self.ums.reset_pin(ctx, person_id)
        except UmsError as e:
            if e.status == 409:
                return None
            raise _api_error(e) from None
        except Unreachable as e:
            raise _api_error(e) from None


def rosters_of(request) -> Rosters | None:
    return getattr(request.app.state, "rosters", None)


def need(rosters: Rosters | None) -> Rosters:
    if rosters is None:
        raise ApiError(409, "ums_needed", NEED_UMS)
    return rosters


# ---------------------------------------------------------------- what the class pages show

def class_list(s: Session, rosters: Rosters | None, who: Principal) -> list[SchoolClass]:
    """The UMS classes this person may manage, each linked to its Kerf row: a teacher's own classes; a school admin's own plus every
    UMS class Kerf has seen in the school. Not signed in with UMS: only the classes Kerf has already seen (admins) or none."""
    rows: dict[str, SchoolClass] = {}
    off = uncovered_ids(s, who.school)
    if who.session and rosters is not None:
        for c in rosters.my_classes(who):
            if c.get("licensed") is False:  # the school has not added it to Kerf: not listed, no Kerf row made
                off.add(c["id"])
                continue
            if c.get("role") == "teacher" or who.is_admin:
                row = link(s, who.school, c["id"], c.get("name") or c.get("code"))
                rows[row.code] = row
    if who.is_admin:
        for row in s.scalars(select(SchoolClass).where(SchoolClass.school_id == who.school, SchoolClass.source == SOURCE)):
            if row.source_id not in off:
                rows.setdefault(row.code, row)
    elif not who.session:
        raise ApiError(409, "ums_needed", NEED_UMS)
    return [rows[k] for k in sorted(rows)]


def pupils(s: Session, rosters: Rosters | None, who: Principal, c: SchoolClass) -> list[dict[str, Any]]:
    doc = need(rosters).members(who, c.source_id)  # type: ignore[arg-type]
    from .ums_live import note_classes

    note_classes([{"id": c.source_id, "name": doc["class"].get("name"), "code": doc["class"].get("code")}])
    out = []
    for m in sorted((m for m in doc["members"] if m.get("role") == "pupil"), key=lambda m: (m.get("pupil_code") or "", m["person_id"])):
        out.append({"pupilId": m["person_id"], "pupilCode": m.get("pupil_code"), "lastLogin": None, "locked": False, "groups": [c.code],
                    **({"displayName": m["name"]} if m.get("name") else {})})
    return out


MAX_NAME_CLASSES = 20  # UMS class rosters read for one list of names (each is cached for a minute per sign-in)


def live_names(s: Session, rosters: Rosters | None, who: Principal, pupil_ids) -> dict[str, str]:
    """Pupils' names for a staff list (the queue, files), read live from UMS class rosters: names stay in UMS and are never stored
    here (docs/AUTH-UMS.md). The classes asked are those in each pupil's own UMS sign-in, then the caller's own classes. Only
    staff signed in with UMS get names; a class UMS will not show them is skipped. Never fails: what it cannot name shows the ID."""
    want = {p for p in pupil_ids if p}
    if not want or rosters is None or not who.staff() or not who.session:
        return {}
    order: list[str] = []
    for pid in sorted(want):
        for cid in pupil_class_ids(s, pid):
            if cid not in order:
                order.append(cid)
    try:
        for c in rosters.my_classes(who):
            if c.get("id") and c["id"] not in order:
                order.append(c["id"])
    except Exception:  # noqa: BLE001 - names are a courtesy; the list still works without them
        pass
    out: dict[str, str] = {}
    for cid in order[:MAX_NAME_CLASSES]:
        if want <= out.keys():
            break
        try:
            doc = rosters.members(who, cid)
        except Exception:  # noqa: BLE001 - not this caller's class, or UMS is down: skip it
            continue
        for m in doc.get("members", []):
            if m.get("person_id") in want and m.get("name") and m["person_id"] not in out:
                out[m["person_id"]] = m["name"]
    return out


def join_info(rosters: Rosters | None, who: Principal) -> dict[str, dict[str, Any]]:
    """UMS class id -> {join_code, join_link} for the caller's own classes (empty if not signed in with UMS or UMS can't say)."""
    if rosters is None or not who.session:
        return {}
    try:
        return {c["id"]: c for c in rosters.my_classes(who)}
    except ApiError:
        return {}


def create_class(s: Session, rosters: Rosters | None, who: Principal, name: str | None, require_approval: bool) -> dict[str, Any]:
    """A new class made in UMS as this teacher, linked to a Kerf row (Kerf's own settings: approval)."""
    from . import services_people as people
    from .services_classes import class_info

    clean = people.clean_name(name)
    if not clean:
        raise ApiError(422, "invalid", "Give the class a name.")
    made = need(rosters).create_class(who, clean)
    row = link(s, who.school, made["id"], made.get("name") or clean)
    row.require_approval = require_approval
    info = class_info(s, row, None, None)  # type: ignore[arg-type]
    info.update(joinCode=made.get("join_code"), joinLink=made.get("join_link"))
    return info


def join_requests(rosters: Rosters | None, who: Principal, c: SchoolClass) -> list[dict[str, Any]]:
    rows = need(rosters).join_requests(who, c.source_id)  # type: ignore[arg-type]
    return [{"id": r["person_id"], "pupilId": r["person_id"], "createdAt": r.get("at"), "status": "pending", "archived": False,
             **({"displayName": r["name"]} if r.get("name") else {})} for r in rows]


def split_name(name: str) -> tuple[str, str | None]:
    parts = name.split()
    return parts[0], (" ".join(parts[1:]) or None)


def add_pupils(s: Session, rosters: Rosters | None, who: Principal, c: SchoolClass, entries: list[dict], pupil_ids: list, generate: int) -> dict[str, list]:
    """New PIN pupils in the UMS class. UMS needs a name for each; a pupil ID is optional (UMS makes one). PINs come back once."""
    from . import services_people as people
    from .services_schools import check_limit

    r = need(rosters)
    if pupil_ids or generate:
        raise ApiError(422, "names_needed", "Your school account needs a name for each new pupil: one name per line (with their pupil ID "
                                            "after a comma if you want to choose it). Pupils already in your school account are added to "
                                            "classes there, in DINO.")
    wanted = []
    for e in entries:
        if not isinstance(e, dict):
            raise ApiError(422, "invalid", "Each pupil is {id?, name}.")
        name = people.clean_name(e.get("name"))
        if not name:
            raise ApiError(422, "names_needed", "Your school account needs a name for each new pupil.")
        pid = str(e.get("id") or "").strip().lower() or None
        if pid is not None and not (2 <= len(pid) <= 20 and all(ch.isascii() and (ch.isalnum() or ch == "-") for ch in pid)):
            raise ApiError(422, "invalid", f"'{pid[:30]}' cannot be a pupil ID in your school account: 2 to 20 letters, digits or -.")
        wanted.append((pid, name))
    if not wanted:
        raise ApiError(422, "invalid", "Give at least one pupil.")
    if len(wanted) > 60:
        raise ApiError(422, "invalid", "Add up to 60 pupils at a time.")
    check_limit(s, c.school_id, "pupilsPerGroup", len(r.pupil_ids(who, c.source_id)), len(wanted))  # type: ignore[arg-type]
    out: dict[str, list] = {"created": [], "added": [], "restored": [], "existing": [], "conflicts": []}
    for pid, name in wanted:
        given, family = split_name(name)
        made = r.create_pupil(who, c.source_id, {"given_name": given, **({"family_name": family} if family else {}), **({"pupil_id": pid} if pid else {})})  # type: ignore[arg-type]
        if made is None or not made.get("person_id"):
            out["conflicts"].append(pid or name)
            continue
        out["created"].append({"pupilId": made["person_id"], "pupilCode": made.get("pupil_id"), "schoolCode": made.get("school_code"),
                               "password": made.get("pin"), "pin": made.get("pin"), "displayName": name})
    return out


def new_pins(s: Session, rosters: Rosters | None, who: Principal, c: SchoolClass, only: list[str] | None) -> list[dict[str, Any]]:
    """New PINs for the class's PIN pupils (all, or those listed), for printing cards. Pupils who sign in with an email are skipped."""
    r = need(rosters)
    members = [m for m in r.members(who, c.source_id)["members"] if m.get("role") == "pupil"]  # type: ignore[arg-type]
    if only is not None:
        want = {str(p) for p in only}
        members = [m for m in members if m["person_id"] in want]
    out = []
    for m in members:
        got = r.reset_pin(who, m["person_id"])
        if not got or not got.get("pin"):
            continue
        school_code, _, code = str(got.get("username") or "").partition(".")
        out.append({"pupilId": m["person_id"], "pupilCode": code or m.get("pupil_code"), "schoolCode": school_code or None,
                    "password": got["pin"], **({"displayName": m["name"]} if m.get("name") else {})})
    return out


def in_class(s: Session, rosters: Rosters | None, who: Principal, c: SchoolClass, pupil_id: str) -> bool:
    """Is the pupil in this UMS class? Asked of UMS as the teacher (the roster), else from the pupil's own sign-in."""
    if rosters is not None and who.session:
        return pupil_id in rosters.pupil_ids(who, c.source_id)  # type: ignore[arg-type]
    return c.source_id in pupil_class_ids(s, pupil_id)
