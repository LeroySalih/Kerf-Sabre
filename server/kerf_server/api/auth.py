"""Who am I, class login/logout."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import services_classes as sc
from ..config import Settings
from ..deps import get_session, get_settings
from ..errors import ApiError
from ..models import Token
from ..sso import auth_config
from .. import services_people as ps
from ..security import SSO_ROLES, Principal, bearer, current_principal, hash_token

router = APIRouter(tags=["auth"])


@router.get("/auth/me")
def me(request: Request, p: Principal = Depends(current_principal), s: Session = Depends(get_session)) -> dict[str, Any]:
    from ..services_schools import plan_of
    from ..models import School

    from .. import services_terms as terms

    row = s.get(School, p.school) if p.school else None
    now = terms.effective(row) if p.school else None
    raw = bearer(request) or ""
    from ..sso import looks_like_jwt

    if looks_like_jwt(raw):
        method = "dino"
    elif raw.startswith("ku_"):
        method = "ums"
    else:
        tok = s.scalar(select(Token).where(Token.token_hash == hash_token(raw)))
        method = tok.method if tok is not None else None
    return {"method": method,"role": p.role, "id": p.id, "school": p.school, "siteAdmin": p.site_admin, "plan": plan_of(row) if p.school else None,
            "schoolName": row.name if row else None, "schoolCode": row.code if row else None,
            # staff see their own name (DINO's, from sign-in, or their staff account's); never sent for pupils or stations
            "name": _staff_name(request, s, p, method, raw) if p.role in ("teacher", "admin", "technician") else None,
            "features": now["features"] if now else None, "limits": now["limits"] if now else None,
            # the school's data agreement in UMS: active, none (not signed: no pupil features) or read_only (ended: nothing can change)
            "dataState": p.data}


def _staff_name(request: Request, s: Session, p: Principal, method: str | None, raw: str) -> str | None:
    if method == "ums":  # read from UMS for this answer only: names stay in UMS (Saudi Arabia), never stored here
        from ..services_ums import display_name

        return display_name(request.app.state.db, getattr(request.app.state, "ums", None), raw)
    return ps.staff_name(s, p.school, p.id)


@router.get("/auth/config")
def config(cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
    return auth_config(cfg)


@router.post("/auth/login")
def login(request: Request, body: dict[str, Any] = Body(...), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)):
    if cfg.auth_mode == "planner":
        raise ApiError(404, "sso_only", "This server uses DINO sign-in. Use 'Sign in with DINO'.")
    for k in ("classCode", "pupilId", "pin"):
        if not isinstance(body.get(k), str) or not body[k].strip():
            raise ApiError(422, "invalid", "Enter your class code, pupil ID and PIN.")
    ip = request.client.host if request.client else "unknown"
    return sc.login(s, cfg, request.app.state.throttle, ip, body["classCode"], body["pupilId"], body["pin"])


@router.post("/auth/profile")
def profile(request: Request, p: Principal = Depends(current_principal), s: Session = Depends(get_session)) -> dict[str, str | None]:
    """Remember this DINO person's display name so staff see it instead of an ID. Asks DINO (userinfo, with the caller's own token); the
    name is stored for staff of their school only, never logged and never an email. A failure is not an error: the ID is shown instead."""
    raw = bearer(request) or ""
    if raw.startswith("ku_"):  # a UMS sign-in: the name stays in UMS; staff get it back for this answer only
        return {"name": _staff_name(request, s, p, "ums", raw) if p.role in ("teacher", "admin", "technician") else None}
    sso = getattr(request.app.state, "sso", None)
    if sso is None or p.role not in SSO_ROLES:
        return {"name": None}
    from ..services_signin import remember as link

    if p.school:
        link(s, "dino", p.id, p.id, p.school)  # the DINO account is this person's DINO identity (their Kerf ID is the DINO ID)
    name = ps.remember(s, p.id, p.school, sso.userinfo_name(bearer(request) or ""))
    return {"name": name}


@router.post("/auth/logout", status_code=204)
def logout(request: Request, _: Principal = Depends(current_principal), s: Session = Depends(get_session)):
    raw = bearer(request) or ""
    if raw.startswith("ku_"):  # a UMS sign-in: also end the Keycloak session, so UMS stops renewing it
        from ..services_ums import logout as ums_logout

        ums_logout(request.app.state.db, getattr(request.app.state, "ums", None), raw)
        return Response(status_code=204)
    row = s.scalar(select(Token).where(Token.token_hash == hash_token(raw)))
    if row is not None and row.expires_at is not None:  # only login sessions: an administrator's token is revoked with kerf-admin
        row.revoked = True
    return Response(status_code=204)


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/auth/staff/login")
def staff_login(request: Request, body: dict[str, Any] = Body(...), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Staff: sign in with school email + password (`{email, password, school?}`) -> `{token, role, id, name, expiresAt, school}`.
    Wrong email or password is one `401 bad_login`; `429 locked` after repeated wrong passwords; `409 choose_school` (details
    `[{school, name}]`) when the same email and password are good at several schools: send again with `school`."""
    from .. import services_staffpw as pw

    return pw.login(s, cfg, request.app.state.throttle, _ip(request), body)


@router.post("/auth/password/forgot")
def password_forgot(request: Request, body: dict[str, Any] = Body(...), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Staff: email me a link to set a new password (`{email, app?}`). The same answer whether or not the address has an account."""
    from .. import services_staffmail as sm

    return sm.forgot(s, request.app.state.mailer, cfg, request.app.state.link_throttle, str(request.base_url), _ip(request), body)


@router.post("/auth/email/start")
def email_start(request: Request, body: dict[str, Any] = Body(...), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
    """The old "email me a sign-in link": now the same as `POST /auth/password/forgot` (the link leads to Choose a password)."""
    return password_forgot(request, body, s, cfg)


@router.post("/auth/email/finish")
def email_finish(body: dict[str, Any] = Body(...), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Use an invite or reset link with the chosen password (`{token, password}`): sets the password, ends the person's other
    sessions and signs them in. `422 password_needed` without a password (the link is not used up); `422 weak_password`."""
    from .. import services_staffmail as sm

    return sm.finish(s, cfg, body)


@router.post("/auth/password/change")
def password_change(request: Request, body: dict[str, Any] = Body(...), p: Principal = Depends(current_principal), s: Session = Depends(get_session)) -> dict[str, Any]:
    """Staff signed in with a Kerf password: change it (`{current, new}`). Their other sessions end; this one stays."""
    from .. import services_staffpw as pw

    return pw.change(s, p.id, p.school, hash_token(bearer(request) or ""), body)


@router.post("/auth/pupil")
def pupil_card_login(request: Request, body: dict[str, Any] = Body(...), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Pupils: sign in with the Pupil Card (`{schoolCode, groupCode, pupilId, password}`) -> `{token, role, id, classCode, expiresAt}`.
    Works on every server whose school has Group code sign-in on; wrong anything is the same 401."""
    for k in ("schoolCode", "groupCode", "pupilId", "password"):
        if not isinstance(body.get(k), str) or not body[k].strip():
            raise ApiError(422, "invalid", "Fill in your school code, group code, pupil ID and password.")
    ip = request.client.host if request.client else "unknown"
    return sc.group_login(s, cfg, request.app.state.throttle, ip, body["schoolCode"], body["groupCode"], body["pupilId"], body["password"])


@router.post("/auth/register")
def register(request: Request, body: dict[str, Any] = Body(...), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Anyone: register a free school (`{schoolName, name, email}`). Emails a confirmation link (24 hours, once); nothing is made
    until it is used. The same answer whatever happens. `403 registration_closed` when the server has registration off."""
    from .. import services_registration as reg

    return reg.start(s, request.app.state.mailer, cfg, request.app.state.link_throttle, str(request.base_url), _ip(request), body)


@router.post("/auth/register/finish")
def register_finish(request: Request, body: dict[str, Any] = Body(...), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Anyone: use a registration link with the chosen password (`{token, password}`): makes the free school and its first admin
    and signs them in. `422 password_needed` without a password (the link is not used up)."""
    from .. import services_registration as reg

    return reg.finish(s, request.app.state.mailer, cfg, body)
