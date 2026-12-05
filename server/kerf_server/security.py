"""Bearer-token authentication. Roles: pupil (own jobs), teacher (their school's classes), admin (their whole school),
station (a school's laser PC and Cutter) and platform (creates schools; sees inside none of them). Everyone but the
platform belongs to exactly one school and can never see another school's data."""
from __future__ import annotations

import re

import hashlib
import secrets
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Database, as_utc, utcnow
from .errors import ApiError
from .models import DEFAULT_SCHOOL, Token

ROLES = ("pupil", "teacher", "admin", "station", "platform")
#: Roles a DINO sign-in can give. `technician` runs the laser stations and nothing else; it is never a stored token.
SSO_ROLES = ("pupil", "teacher", "admin", "technician")
#: Roles that, when DINO is the only way in, may only be held by a DINO sign-in (never by a long-lived token).
PERSON_ROLES = ("pupil", "teacher", "admin", "technician")
_PREFIX = {"pupil": "kp", "teacher": "kt", "admin": "ka", "station": "ks", "platform": "kx"}


@dataclass(frozen=True)
class Principal:
    role: str
    id: str
    school: str | None = None  # None only for the platform role
    #: A site admin of Kerf (the Platform site). A DINO sign-in listed in KERF_SITE_ADMINS, or a stored platform token. Separate from the school role.
    site_admin: bool = False
    #: The UMS sign-in behind this request (`UmsSession.id`), for calls to UMS made as this person. None for every other sign-in.
    session: str | None = None
    #: The school's data agreement from UMS: active (also a pilot), none (not signed yet) or read_only (ended). Active for other sign-ins.
    data: str = "active"

    @property
    def is_teacher(self) -> bool:
        """Teachers and school admins (an admin can do everything a teacher can, for every class in the school)."""
        return self.role in ("teacher", "admin")

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_station(self) -> bool:
        return self.role == "station"

    @property
    def is_technician(self) -> bool:
        return self.role == "technician"

    @property
    def can_override_queue(self) -> bool:
        """Teachers, admins and technicians (who run the lasers) may skip the queue, which a camera calibration needs."""
        return self.role in ("teacher", "admin", "technician")

    def staff(self) -> bool:
        """Teachers, admins, technicians and stations see every job in their school; pupils only their own."""
        return self.role in ("teacher", "admin", "technician", "station")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(role: str) -> str:
    return f"{_PREFIX[role]}_{secrets.token_urlsafe(24)}"


def issue_token(db: Database, role: str, subject_id: str, label: str | None = None, school: str | None = None) -> str:
    """Everyone except the platform belongs to a school: the default school unless another is named."""
    school = None if role == "platform" else (school or DEFAULT_SCHOOL)
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if not subject_id or len(subject_id) > 64 or not all(c.isalnum() or c in "_-" for c in subject_id):
        raise ValueError("id may only contain letters, digits, '_' and '-' (it is an ID, never a name)")
    token = new_token(role)
    with db.session() as s:
        s.add(Token(token_hash=hash_token(token), role=role, subject_id=subject_id, label=label, school_id=school))
    return token


def lookup(session: Session, token: str, people_tokens: bool = True) -> Principal | None:
    """`people_tokens` False (DINO is the only way in): only stations and the platform owner may hold a stored token."""
    row = session.scalar(select(Token).where(Token.token_hash == hash_token(token), Token.revoked.is_(False)))
    if row is not None and not people_tokens and row.role in PERSON_ROLES and row.method not in ("password", "email", "group", "ums"):
        return None  # sessions from staff email + password, an emailed link (before passwords) or a Pupil Card are allowed alongside DINO
    if row is None or (row.expires_at is not None and as_utc(row.expires_at) <= utcnow()):
        return None  # unknown, revoked or expired
    return Principal(row.role, row.subject_id, None if row.role == "platform" else (row.school_id or DEFAULT_SCHOOL), site_admin=row.role == "platform")


def bearer(request: Request) -> str | None:
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip() or None
    return None


def current_principal(request: Request) -> Principal:
    p = _principal(request)
    agreement_guard(request, p)
    return p


#: Writes that still work when a school's agreement has ended (read_only): signing in and out, the open tabs, DXF clean-up (a
#: calculation that stores nothing) and exports. Everything else that changes something is refused (docs/AUTH-UMS.md).
READ_ONLY_OK = re.compile(r"^/api/v1/(auth/|workspace$|dxf/cleanup$|exports?/|schools(/|$)|platform/)")
#: Pupil features and teacher tools that stay off until the school has signed its data agreement (none): making classes, adding
#: pupils, PINs, passwords and cards, join approvals, activities for pupils.
NO_AGREEMENT_BLOCKED = re.compile(r"^/api/v1/(classes$|classes/[^/]+/(pupils|passwords|join-requests/|activities)|pupils/[^/]+/reset-(pin|password)|groups/join)")
WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def school_data_state(db: "Database", school: str | None) -> str:
    """The school's data agreement as the latest UMS sign-in of anyone in it saw it (session state, not a copy); active otherwise.
    Lets a station token (the Cutter) or any other sign-in be held to the same rule."""
    if not school:
        return "active"
    from .models import UmsSession

    with db.session() as s:
        v = s.scalar(select(UmsSession.data).where(UmsSession.school_id == school, UmsSession.stage == "active", UmsSession.data.is_not(None))
                     .order_by(UmsSession.context_exp.desc()).limit(1))
    return v or "active"


def agreement_guard(request: Request, p: Principal) -> None:
    """One check for every request: a school whose UMS data agreement ended changes nothing; one that has not signed yet gets no
    pupil features. Reading, opening and downloading always work."""
    if request.method not in WRITES or not p.school or p.role == "platform":
        return
    path = request.url.path
    state = p.data if p.session else school_data_state(request.app.state.db, p.school)
    if state == "read_only" and not READ_ONLY_OK.match(path):
        raise ApiError(403, "school_read_only", "Your school's agreement with mr-salih.org has ended. Kerf is read-only: you can look at "
                                                "and download work, but not change it.")
    if state == "none" and NO_AGREEMENT_BLOCKED.match(path):
        raise ApiError(403, "school_agreement_required", "Your school needs to sign its data agreement in UMS first.")


def _principal(request: Request) -> Principal:
    token = bearer(request)
    if not token:
        raise ApiError(401, "unauthorized", "Send your token as 'Authorization: Bearer <token>'.")
    from .sso import looks_like_jwt

    if looks_like_jwt(token):  # a planner-004 (DINO) sign-in; never a station or the platform
        sso = getattr(request.app.state, "sso", None)
        if sso is None:
            raise ApiError(401, "unauthorized", "Sign-in with DINO is not turned on for this server.")
        p = sso.principal(token)
        from .services_signin import allowed

        with request.app.state.db.session() as s:
            if not p.site_admin and not allowed(s, p.school, "dino"):
                raise ApiError(403, "sign_in_off", "Sign-in with DINO is switched off for this school. Ask your school's Kerf admin.")
            if p.role == "pupil":
                from .services_classes import is_archived

                if is_archived(s, p.id):
                    raise ApiError(403, "archived", "Your Kerf account has been archived. Ask your teacher.")
        return p
    db: Database = request.app.state.db
    from .ums import TOKEN_PREFIX

    if token.startswith(TOKEN_PREFIX):  # a UMS sign-in: the server renews its context token when it is about to run out
        ums = getattr(request.app.state, "ums", None)
        if ums is None:
            raise ApiError(401, "unauthorized", "Sign-in with the school identity service is not turned on for this server.")
        from .services_ums import principal

        return principal(db, ums, request.app.state.settings, token)
    with db.session() as s:
        p = lookup(s, token, request.app.state.settings.auth_mode != "planner")
    if p is None:
        raise ApiError(401, "unauthorized", "That token is not recognised or has been revoked.")
    return p


def require(*roles: str):
    """Dependency: the caller must hold one of these roles. Teachers pass for pupil endpoints, and admins wherever teachers do."""
    allowed = set(roles) | ({"teacher"} if "pupil" in roles else set())
    allowed |= {"admin"} if "teacher" in allowed else set()
    allowed |= {"technician"} if "station" in allowed else set()  # a technician runs the laser stations from the browser

    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if p.role not in allowed:
            raise ApiError(403, "forbidden", f"This needs one of: {', '.join(sorted(allowed))}.")
        return p

    return dep


def require_site_admin(p: Principal = Depends(current_principal)) -> Principal:
    """Dependency: the Platform site. Only Kerf's site admins (never a school's own admins)."""
    if not p.site_admin:
        raise ApiError(403, "forbidden", "This is for Kerf's site admins only.")
    return p
