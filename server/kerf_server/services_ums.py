"""The UMS sign-in flow on the Kerf side (docs/AUTH-UMS.md): start, callback, group picker, ticket, renewal, sign-out.

Network calls to Keycloak and UMS are never made inside a database transaction. IDs only in logs.
"""
from __future__ import annotations

import hmac
import logging
import secrets
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from .config import Settings
from .db import Database, as_utc, utcnow
from .errors import ApiError
from .models import School, Token, UmsSession
from .security import Principal, hash_token
from .ums import (LOGIN_MINUTES, RENEW_BEFORE_S, TICKET_SECONDS, Ums, UmsError, Unreachable, classes_from_caps, covered_classes, data_state, deadline,
                  new_session_token, pkce_challenge, role_from_caps, sha, utc)

log = logging.getLogger("kerf.ums")
audit = logging.getLogger("kerf.audit")

APPS = ("editor", "admin")


#: What to tell the person for each refusal UMS can give (docs/AUTH-UMS.md). Never their name, email or UMS's own wording.
REFUSALS: dict[str, str] = {
    "app_not_enabled": "Your school hasn't switched on Kerf yet. Ask your school admin.",
    "school_agreement_required": "Your school hasn't finished setting up yet. Ask your teacher.",
    "school_data_expired": "Your school's account has closed.",
    "no_school": "Your account isn't in a school that uses mr-salih.org apps.",
    "signup_required": "Your account isn't finished. Ask your teacher.",
    "app_access_pending": "Kerf hasn't let your account in yet. Ask your teacher.",
    "app_access_revoked": "Kerf no longer lets your account in. Ask your teacher.",
    "account_not_active": "Your account is switched off. Ask your school.",
    "school_read_only": "Your school's agreement with mr-salih.org has ended. Kerf is read-only: you can look at and download work, but not change it.",
}


def refusal_message(e: UmsError, fallback: str) -> str:
    return REFUSALS.get(e.code, fallback)


class SignInProblem(Exception):
    """Shown to the person on a plain page (never their name or email)."""

    def __init__(self, message: str, app: str = "editor"):
        super().__init__(message)
        self.message, self.app = message, app


# --- 1. start ----------------------------------------------------------------------------------------------------------------------------

def start(db: Database, ums: Ums, app: str, pupil_pin: bool = False) -> tuple[str, str]:
    """Returns (the Keycloak address to send the browser to, the login's id for the browser-binding cookie)."""
    app = app if app in APPS else "editor"
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    login_id = secrets.token_urlsafe(24)
    with db.session() as s:
        _sweep(s)
        s.add(UmsSession(id=login_id, stage="login", app=app, state_hash=sha(state), verifier_enc=ums.seal(verifier),
                         expires_at=deadline(minutes=LOGIN_MINUTES)))
    return ums.authorize_url(state, pkce_challenge(verifier), pupil_pin), login_id


def _sweep(s) -> None:
    """Forget logins, pickers and tickets that ran out, and sessions past their end."""
    for row in s.scalars(select(UmsSession).where(UmsSession.expires_at < utcnow()).limit(200)):
        s.delete(row)


def _same(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(str(a), str(b))


# --- 2. callback -------------------------------------------------------------------------------------------------------------------------

def callback(db: Database, ums: Ums, cfg: Settings, params: dict[str, str], cookie: str | None) -> dict[str, Any]:
    """Keycloak sent the browser back. Returns {"ticket", "app"} when signed in, or {"pick": [{group_id, name}], "login", "app"}."""
    state = params.get("state") or ""
    with db.session() as s:
        row = s.scalar(select(UmsSession).where(UmsSession.state_hash == sha(state), UmsSession.stage == "login")) if state else None
        if row is None or as_utc(row.expires_at) <= utcnow():  # type: ignore[operator]
            raise SignInProblem("That sign-in did not start here, or it took too long. Please start again.")
        app = row.app
        if not _same(row.id, cookie):  # the browser that came back is not the one that left: refuse (login CSRF)
            raise SignInProblem("That sign-in started in another browser. Please start again here.", app)
        verifier = ums.unseal(row.verifier_enc)
        login_id = row.id
        row.state_hash, row.verifier_enc = None, None  # used once
    if params.get("error"):
        _drop(db, login_id)
        raise SignInProblem("Sign-in was cancelled." if params["error"] == "access_denied" else "The sign-in service would not sign you in. Please try again.", app)
    if not params.get("code") or not verifier:
        _drop(db, login_id)
        raise SignInProblem("The sign-in did not finish. Please start again.", app)
    try:
        tokens = ums.exchange_code(params["code"], verifier)
        groups = ums.my_groups(tokens["access_token"])
    except Unreachable:
        _drop(db, login_id)
        raise SignInProblem("Can't reach the school sign-in service right now. Please try again in a minute.", app) from None
    except UmsError as e:
        _drop(db, login_id)
        log.info("UMS sign-in refused at the start: %s", e)
        raise SignInProblem(refusal_message(e, "The school sign-in service would not sign you in. Please try again."), app) from None
    if not groups:
        _drop(db, login_id)
        raise SignInProblem("Your account is not in a school or group yet. Ask your school to add you.", app)
    with db.session() as s:
        row = s.get(UmsSession, login_id)
        row.refresh_enc = ums.seal(tokens.get("refresh_token"))
        if len(groups) > 1:
            row.stage, row.groups, row.access_enc = "pick", groups, ums.seal(tokens["access_token"])
            row.expires_at = deadline(minutes=LOGIN_MINUTES)
            return {"pick": groups, "login": login_id, "app": app}
    return choose(db, ums, cfg, login_id, groups[0]["group_id"], tokens["access_token"], groups[0]["name"])


def pick(db: Database, ums: Ums, cfg: Settings, login_id: str, group_id: str, cookie: str | None) -> dict[str, Any]:
    """The person chose a group on the picker."""
    with db.session() as s:
        row = s.get(UmsSession, login_id or "")
        if row is None or row.stage != "pick" or as_utc(row.expires_at) <= utcnow() or not _same(row.id, cookie):  # type: ignore[operator]
            raise SignInProblem("That sign-in took too long or did not start here. Please start again.")
        chosen = next((g for g in row.groups or [] if g.get("group_id") == group_id), None)
        if chosen is None:
            raise SignInProblem("Choose one of the groups shown.", row.app)
        access = ums.unseal(row.access_enc)
        row.access_enc, row.groups = None, None
    if not access:
        _drop(db, login_id)
        raise SignInProblem("That sign-in took too long. Please start again.")
    return choose(db, ums, cfg, login_id, group_id, access, chosen["name"])


def _drop(db: Database, login_id: str) -> None:
    with db.session() as s:
        row = s.get(UmsSession, login_id)
        if row is not None:
            s.delete(row)


def choose(db: Database, ums: Ums, cfg: Settings, login_id: str, group_id: str, access: str, group_name: str) -> dict[str, Any]:
    """Get and check a context token for this group, find (or make) the Kerf school, and leave a one-time ticket for the sign-in page."""
    with db.session() as s:
        app = s.get(UmsSession, login_id).app
    try:
        ctx, notices = ums.context_and_notices(access, group_id)
        claims = ums.verify(ctx)
    except Unreachable:
        _drop(db, login_id)
        raise SignInProblem("Can't reach the school sign-in service right now. Please try again in a minute.", app) from None
    except UmsError as e:
        _drop(db, login_id)
        log.info("UMS context refused: %s", e)
        raise SignInProblem(refusal_message(e, "The school sign-in service would not let you into that group. Please try again."), app) from None
    role = role_from_caps(claims.get("caps"))
    if role is None:
        _drop(db, login_id)
        raise SignInProblem("Your account has no role that can use Kerf in that group (pupil, teacher, technician or admin).", app)
    if claims["grp"] != group_id:
        _drop(db, login_id)
        raise SignInProblem("The sign-in service answered for another group. Please start again.", app)
    _plan_from_ums(ums, ctx, group_id)
    from .ums_live import note_school

    note_school(group_id, group_name)
    classes = _covered(ums, ctx, claims)
    ticket = secrets.token_urlsafe(32)
    with db.session() as s:
        school = _school_for(s, cfg, group_id, group_name, role, app)
        _check_pupil(s, role, claims["sub"], app)
        row = s.get(UmsSession, login_id)
        row.stage, row.ticket_hash, row.expires_at = "ready", sha(ticket), deadline(seconds=TICKET_SECONDS)
        row.group_id, row.person_id, row.role, row.school_id = group_id, claims["sub"], role, school.id
        row.sid = str(claims.get("sid") or "")[:64] or None
        row.ent = str(claims.get("ent") or "")[:40] or None
        row.classes = classes
        row.data = data_state(claims)
        row.context_enc, row.context_exp = ums.seal(ctx), utc(float(claims["exp"]))
    ums.hold_notices(login_id, notices)
    audit.info("ums_sign_in person=%s school=%s role=%s", claims["sub"], school.id, role)
    return {"ticket": ticket, "app": app}


def _covered(ums: Ums, ctx: str, claims: dict[str, Any]) -> dict[str, Any]:
    """The token's class ids, less the classes the school has not added to Kerf (read from UMS at each sign-in and renewal)."""
    try:
        mine = ums.my_classes(ctx)
    except (Unreachable, UmsError) as e:
        log.info("could not read which classes Kerf covers: %s", e)
        mine = None
    from .ums_live import note_classes

    note_classes(mine)
    return covered_classes(classes_from_caps(claims.get("caps")), mine)


def _plan_from_ums(ums: Ums, ctx: str, group_id: str) -> str | None:
    """The group's tier (free or paid) from UMS, with its `features`, held in memory (services_terms.UMS_PLANS), never stored;
    None if UMS cannot say (the last answer stays). No billing logic here."""
    from .services_terms import hold_ums_plan

    try:
        doc = ums.entitlements(ctx, group_id)
    except (Unreachable, UmsError) as e:
        log.info("could not read the group's plan from UMS: %s", e)
        return None
    return hold_ums_plan(group_id, doc)


def _school_for(s, cfg: Settings, group_id: str, group_name: str, role: str, app: str) -> School:
    row = s.scalar(select(School).where(School.ums_group_id == group_id))
    if row is None:
        if role not in ("admin", "teacher"):  # a school's Kerf appears when its staff first sign in (UMS has checked the school)
            raise SignInProblem("Your school does not use Kerf yet. Ask a teacher or your school's admin to open Kerf first.", app)
        from .services_schools import create_school, school_id_for

        row = create_school(s, school_id_for(s, group_name or "school"), group_id)
        audit.info("ums_school_created school=%s", row.id)
        if cfg.demo_queue:  # the preview copy only: a new school gets demo files in its queue straight away
            from .demo_queue import fill_school_safely

            fill_school_safely(s, cfg, row.id)
    return row


def _check_pupil(s, role: str, person_id: str, app: str) -> None:
    if role == "pupil":
        from .services_classes import is_archived

        if is_archived(s, person_id):
            raise SignInProblem("Your Kerf account has been archived. Ask your teacher.", app)


# --- 3. the ticket -----------------------------------------------------------------------------------------------------------------------

def redeem(db: Database, cfg: Settings, ticket: str, ums: Ums | None = None) -> dict[str, Any]:
    """The sign-in page trades its one-time ticket for a Kerf session token (`ku_...`)."""
    if not isinstance(ticket, str) or not 20 <= len(ticket) <= 200:
        raise ApiError(401, "bad_ticket", "That sign-in has expired. Please sign in again.")
    token = new_session_token()
    with db.session() as s:
        row = s.scalar(select(UmsSession).where(UmsSession.ticket_hash == sha(ticket), UmsSession.stage == "ready"))
        if row is None or as_utc(row.expires_at) <= utcnow():  # type: ignore[operator]
            raise ApiError(401, "bad_ticket", "That sign-in has expired. Please sign in again.")
        ends = deadline(minutes=cfg.session_hours * 60)
        row.stage, row.ticket_hash, row.token_hash, row.expires_at = "active", None, hash_token(token), ends
        s.add(Token(token_hash=row.token_hash, role=row.role, subject_id=row.person_id, school_id=row.school_id, expires_at=ends,
                    method="ums", label="UMS sign-in"))
        out = {"token": token, "role": row.role, "id": row.person_id, "app": row.app, "dataState": row.data or "active",
               "expiresAt": ends.isoformat().replace("+00:00", "Z")}
        sid = row.id
    # UMS's sign-in notices, shown once by the sign-in page, which then calls /auth/ums/notices/seen. Held in memory only.
    out["notices"] = ums.peek_notices(sid) if ums is not None else []
    return out


def notices_seen(db: Database, ums: Ums, token: str, ids: Any) -> None:
    """The person has read these notices: tell UMS (with a fresh Keycloak access token) and forget them here."""
    if not isinstance(ids, list) or not all(isinstance(i, str) and 0 < len(i) <= 64 for i in ids) or len(ids) > 10:
        raise ApiError(422, "invalid", "ids must be a list of notice ids.")
    with db.session() as s:
        row = s.scalar(select(UmsSession).where(UmsSession.token_hash == hash_token(token), UmsSession.stage == "active"))
        if row is None:
            raise ApiError(401, "unauthorized", GONE)
        sid, refresh = row.id, ums.unseal(row.refresh_enc)
    held = {n["id"] for n in ums.peek_notices(sid)}
    ids = [i for i in ids if i in held]
    if not ids or not refresh:
        ums.drop_notices(sid)
        return
    with ums.lock_for(sid):
        try:
            tokens = ums.refresh(refresh)
            ums.notices_seen(tokens["access_token"], ids)
        except (Unreachable, UmsError) as e:
            log.info("could not mark UMS notices seen: %s", e)  # they come back at the next sign-in: no harm
            return
        finally:
            ums.drop_notices(sid)
        with db.session() as s:
            row = s.get(UmsSession, sid)
            if row is not None and tokens.get("refresh_token"):
                row.refresh_enc = ums.seal(tokens["refresh_token"])


# --- 4. each request ---------------------------------------------------------------------------------------------------------------------

def _end(db: Database, ums: Ums | None, session_id: str) -> None:
    refresh = None
    with db.session() as s:
        row = s.get(UmsSession, session_id)
        if row is None:
            return
        if ums is not None:
            refresh = ums.unseal(row.refresh_enc)
        if row.token_hash:
            tok = s.scalar(select(Token).where(Token.token_hash == row.token_hash))
            if tok is not None:
                tok.revoked = True
        s.delete(row)
    if refresh and ums is not None:
        ums.logout(refresh)


GONE = "Your sign-in has ended. Please sign in again."


def principal(db: Database, ums: Ums, cfg: Settings, token: str) -> Principal:
    """The person behind a `ku_` token, renewing the UMS context token first when it is about to run out."""
    th = hash_token(token)
    with db.session() as s:
        tok = s.scalar(select(Token).where(Token.token_hash == th, Token.revoked.is_(False), Token.method == "ums"))
        row = s.scalar(select(UmsSession).where(UmsSession.token_hash == th, UmsSession.stage == "active"))
        if tok is None or row is None or (tok.expires_at is not None and as_utc(tok.expires_at) <= utcnow()):  # type: ignore[operator]
            raise ApiError(401, "unauthorized", GONE)
        sid, exp = row.id, as_utc(row.context_exp)
        current = Principal(row.role, row.person_id, row.school_id, site_admin=row.person_id in cfg.site_admins, session=row.id,
                            data=row.data or "active")
    if exp is not None and (exp - datetime.now(timezone.utc)).total_seconds() > RENEW_BEFORE_S:
        return current
    with ums.lock_for(sid):
        return _renew(db, ums, cfg, sid, current)


def _renew(db: Database, ums: Ums, cfg: Settings, sid: str, current: Principal) -> Principal:
    with db.session() as s:
        row = s.get(UmsSession, sid)
        if row is None:
            raise ApiError(401, "unauthorized", GONE)
        exp = as_utc(row.context_exp)
        if exp is not None and (exp - datetime.now(timezone.utc)).total_seconds() > RENEW_BEFORE_S:
            return Principal(row.role, row.person_id, row.school_id, site_admin=row.person_id in cfg.site_admins, session=row.id,
                         data=row.data or "active")  # another request renewed it
        refresh, group_id, old_ent = ums.unseal(row.refresh_enc), row.group_id, row.ent
    still_good = exp is not None and exp > datetime.now(timezone.utc)
    if not refresh:
        _end(db, None, sid)
        raise ApiError(401, "unauthorized", GONE)
    try:
        tokens = ums.refresh(refresh)
        ctx = ums.context(tokens["access_token"], group_id)
        claims = ums.verify(ctx)
    except Unreachable as e:
        log.warning("could not renew a UMS sign-in (session kept while its token lasts): %s", e)
        if still_good:
            return current
        raise ApiError(503, "ums_unavailable", "Can't reach the school sign-in service right now. Try again in a minute.") from None
    except UmsError as e:
        log.info("UMS sign-in ended at renewal: %s", e)
        _end(db, None, sid)
        if e.code in REFUSALS and e.code != "school_read_only":  # say why, not just "signed out"
            raise ApiError(401, e.code, REFUSALS[e.code]) from None
        raise ApiError(401, "unauthorized", GONE) from None
    role = role_from_caps(claims.get("caps"))
    if role is None or claims["grp"] != group_id:
        _end(db, ums, sid)
        raise ApiError(403, "forbidden", "Your account no longer has a role that can use Kerf in this group.")
    from .services_terms import UMS_PLANS
    from .ums_live import SCHOOL_NAMES, note_school

    if claims.get("ent") != old_ent or group_id not in UMS_PLANS:
        _plan_from_ums(ums, ctx, group_id)
    if group_id not in SCHOOL_NAMES:  # e.g. after a restart: the group list carries its name
        try:
            note_school(group_id, next((g["name"] for g in ums.my_groups(tokens["access_token"]) if g["group_id"] == group_id), None))
        except (Unreachable, UmsError):
            pass
    classes = _covered(ums, ctx, claims)
    with db.session() as s:
        row = s.get(UmsSession, sid)
        if row is None:
            raise ApiError(401, "unauthorized", GONE)
        row.refresh_enc = ums.seal(tokens.get("refresh_token") or refresh)
        row.context_enc, row.context_exp, row.role = ums.seal(ctx), utc(float(claims["exp"])), role
        row.ent = str(claims.get("ent") or "")[:40] or None
        row.classes = classes
        row.data = data_state(claims)
        tok = s.scalar(select(Token).where(Token.token_hash == row.token_hash))
        if tok is not None and tok.role != role:
            tok.role = role
        if role == "pupil":
            from .services_classes import is_archived

            if is_archived(s, row.person_id):
                raise ApiError(403, "archived", "Your Kerf account has been archived. Ask your teacher.")
        return Principal(role, row.person_id, row.school_id, site_admin=row.person_id in cfg.site_admins, session=row.id,
                         data=row.data or "active")


def logout(db: Database, ums: Ums | None, token: str) -> None:
    with db.session() as s:
        row = s.scalar(select(UmsSession).where(UmsSession.token_hash == hash_token(token)))
        sid = row.id if row is not None else None
    if sid:
        _end(db, ums, sid)


def display_name(db: Database, ums: Ums | None, token: str) -> str | None:
    """A member of staff's own name, read from UMS for this answer only: never stored here, never logged."""
    if ums is None:
        return None
    with db.session() as s:
        row = s.scalar(select(UmsSession).where(UmsSession.token_hash == hash_token(token), UmsSession.stage == "active"))
        ctx = ums.unseal(row.context_enc) if row is not None else None
    if not ctx:
        return None
    try:
        doc = ums.person(ctx)
    except (Unreachable, UmsError):
        return None
    from .services_people import clean_name

    parts = [doc.get(k) for k in ("given_name", "family_name")] if isinstance(doc, dict) else []
    return clean_name(" ".join(p for p in parts if isinstance(p, str) and p.strip()))


def plan_fetcher(db: Database, ums: Ums):
    """For services_terms.FETCH: a group's entitlements, read with the context token of one of its people who is signed in now
    (session state, not a copy). None when nobody of the group is signed in."""

    def fetch(group_id: str) -> Any:
        with db.session() as s:
            row = s.scalar(select(UmsSession).where(UmsSession.group_id == group_id, UmsSession.stage == "active")
                           .order_by(UmsSession.context_exp.desc()).limit(1))
            live = row is not None and row.context_exp is not None and as_utc(row.context_exp) > utcnow()  # type: ignore[operator]
            ctx = ums.unseal(row.context_enc) if live else None
        return ums.entitlements(ctx, group_id) if ctx else None

    return fetch

