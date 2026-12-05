"""Schools, and the staff (admins, teachers, station tokens) who belong to them.

A school is the wall between organisations: classes, pupils, activities, files, lasers, the queue and materials all
belong to one school, and nobody in it can see or change another school's. The platform role (the person running the
server) sees the list of schools and nothing inside one. Schools appear when a UMS school's staff first sign in; their names and
plans stay in UMS.
"""
from __future__ import annotations


import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Database, iso
from .errors import ApiError
from .models import School, Token
from .security import ROLES, issue_token
from .services_seed import seed_presets

SCHOOL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
#: Letters and digits that cannot be mistaken for one another when read off a board (no 0/O, 1/I/L, 5/S, 2/Z, 8/B): Kerf's group codes.
CODE_ALPHABET = "ACDEFGHJKMNPQRTUVWXY34679"
STAFF_ROLES = ("admin", "teacher", "station")


def auto_approve_on(s: Session, school_id: str | None, default: bool) -> bool:
    row = s.get(School, school_id) if school_id else None
    return default if row is None or row.auto_approve is None else bool(row.auto_approve)


def plan_of(row: School | None) -> str:
    """free or paid, from UMS (services_terms)."""
    from . import services_terms as terms

    return terms.plan_name(row)


def is_paid(s: Session, school_id: str | None) -> bool:
    """May this school send files to the laser (paid, or free terms that include it)?"""
    from . import services_terms as terms

    return terms.has(s, school_id, "laser")


def require_paid(s: Session, school_id: str | None, feature: str = "laser") -> None:
    from . import services_terms as terms

    terms.require(s, school_id, feature)


def check_limit(s: Session, school_id: str | None, limit: str, current: int, adding: int = 1) -> None:
    """409 `limit_reached` past one of the school's limits (`services_terms`)."""
    from . import services_terms as terms

    terms.check_limit(s, school_id, limit, current, adding)


def school_doc(s: School, default_auto_approve: bool = True) -> dict:
    """`name` is the UMS school's, read live (None until Kerf has seen it since the server started)."""
    from .ums_live import school_name

    return {"id": s.id, "name": school_name(s), "plan": plan_of(s), "umsGroupId": s.ums_group_id, "createdAt": iso(s.created_at),
            "autoApprove": default_auto_approve if s.auto_approve is None else bool(s.auto_approve)}


def list_schools(s: Session) -> list[dict]:
    return [school_doc(x) for x in s.scalars(select(School).order_by(School.id))]


def create_school(s: Session, school_id: str, group_id: str | None = None) -> School:
    """A Kerf school for a UMS school group (made on its first staff sign-in), or, on a development server, on its own."""
    school_id = (school_id or "").strip().lower()
    if not SCHOOL_ID_RE.match(school_id):
        raise ApiError(422, "invalid", "A school ID is lower-case letters, digits and - (up to 32), e.g. westfield-high.")
    if s.get(School, school_id) is not None:
        raise ApiError(409, "conflict", f"There is already a school '{school_id}'.")
    school = School(id=school_id, ums_group_id=group_id)
    s.add(school)
    s.flush()
    seed_presets(s, school_id)
    return school


def staff(s: Session, school: str) -> list[dict]:
    q = select(Token).where(Token.school_id == school, Token.role.in_(STAFF_ROLES), Token.revoked.is_(False)).order_by(Token.role, Token.subject_id)
    return [{"role": t.role, "id": t.subject_id, "label": t.label, "createdAt": iso(t.created_at)} for t in s.scalars(q)]


def add_staff(db: Database, school: str, role: str, subject_id: str, label: str | None) -> str:
    """A new teacher, admin or station token for the school. Returned once: only its hash is stored."""
    if role not in STAFF_ROLES:
        raise ApiError(422, "invalid", f"role must be one of {', '.join(STAFF_ROLES)}.")
    try:
        return issue_token(db, role, subject_id, label, school)
    except ValueError as exc:
        raise ApiError(422, "invalid", str(exc)) from exc


def revoke_staff(s: Session, school: str, subject_id: str) -> int:
    n = 0
    for t in s.scalars(select(Token).where(Token.school_id == school, Token.subject_id == subject_id, Token.role.in_(STAFF_ROLES), Token.revoked.is_(False))):
        t.revoked = True
        n += 1
    if n == 0:
        raise ApiError(404, "not_found", f"There is no teacher, admin or station '{subject_id}' in this school.")
    return n


def school_id_for(s: Session, name: str) -> str:
    """A school ID made from the name: lower case, dashes, at most 32 characters, unique (`-2`, `-3`... on a clash)."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:32].strip("-") or "school"
    if s.get(School, base) is None:
        return base
    for n in range(2, 10_000):
        tail = f"-{n}"
        cand = base[: 32 - len(tail)].strip("-") + tail
        if s.get(School, cand) is None:
            return cand
    raise ApiError(500, "error", "Could not make a school ID. Try again.")
