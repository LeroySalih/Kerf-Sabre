"""Who am I, sign-out, and the development servers' class login. Everyone else signs in through the school account (dino-ums):
see api/ums.py. Kerf has no sign-up, password or account endpoints of its own."""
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
    from ..ums_live import school_name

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
            "schoolName": school_name(row), "schoolCode": None,  # the name is UMS's (held in memory); Kerf has no school codes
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
