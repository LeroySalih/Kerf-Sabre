"""Sign in with UMS (docs/AUTH-UMS.md): /auth/ums/start, /auth/ums/callback (the Keycloak redirect URI), /auth/ums/pick, /auth/ums/redeem."""
from __future__ import annotations

import html
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Body, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .. import services_ums as su
from ..errors import ApiError

router = APIRouter(tags=["auth"])

COOKIE = "kerf_ums"
COOKIE_PATH = "/api/v1/auth/ums"


def _ums(request: Request):
    ums = getattr(request.app.state, "ums", None)
    if ums is None:
        raise ApiError(404, "ums_off", "Sign-in with the school identity service is not turned on for this server.")
    return ums


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{html.escape(title)} · Kerf</title>
<style>body{{font-family:system-ui,sans-serif;background:#f6f7f9;color:#111827;margin:0;display:grid;place-items:center;min-height:100vh}}
main{{background:#fff;border-radius:14px;box-shadow:0 2px 14px rgba(0,0,0,.08);padding:28px 32px;max-width:440px;width:calc(100% - 48px)}}
h1{{font-size:1.35rem;margin:0 0 12px}}p{{line-height:1.5}}form{{display:grid;gap:10px;margin-top:16px}}
button{{font:inherit;padding:12px 14px;border-radius:10px;border:1px solid #d1d5db;background:#fff;text-align:left;cursor:pointer}}
button:hover,button:focus-visible{{border-color:#2563eb;outline:2px solid #2563eb33}}a{{color:#2563eb}}</style></head>
<body><main>{body}</main></body></html>"""
    return HTMLResponse(doc, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _app(app: str) -> str:
    return app if app in ("editor", "admin") else "editor"


def _problem(p: su.SignInProblem) -> HTMLResponse:
    back = "/sign-in?" + urlencode({"app": _app(p.app)})
    resp = _page("Sign-in did not work", f"<h1>Sign-in did not work</h1><p>{html.escape(p.message)}</p>"
                                          f'<p><a href="{html.escape(back)}">Back to sign in</a></p>'
                                          "<p>Signed in with the wrong account? Sign out of the school account, then sign in again.</p>"
                                          f'<form method="get" action="{COOKIE_PATH}/sign-out"><input type="hidden" name="app" value="{html.escape(_app(p.app))}">'
                                          f'<button type="submit" data-sign-out>Sign out</button></form>', 400)
    resp.delete_cookie(COOKIE, path=COOKIE_PATH)
    return resp


def _done(request: Request, out: dict[str, Any]):
    if "pick" in out:
        buttons = "".join(f'<button type="submit" name="group" value="{html.escape(g["group_id"])}">{html.escape(g["name"])}</button>'
                          for g in out["pick"])
        return _page("Choose your school", "<h1>Choose your school or group</h1><p>Your account is in more than one. Which one are you using Kerf for now?</p>"
                                           f'<form method="post" action="{COOKIE_PATH}/pick"><input type="hidden" name="login" value="{html.escape(out["login"])}">'
                                           f"{buttons}</form>")
    resp = RedirectResponse("/sign-in?" + urlencode({"ums": out["ticket"], "app": out["app"]}), status_code=303)
    resp.delete_cookie(COOKIE, path=COOKIE_PATH)
    return resp


@router.get("/auth/ums/start")
def start(request: Request, app: str = "editor", pupil: str = ""):
    """Send the browser to Keycloak. A short-lived cookie ties the return to this browser. `pupil=pin`: a pupil with a card from
    their school account (school code, pupil ID, PIN) gets Keycloak's pupil card form."""
    ums = _ums(request)
    url, login_id = su.start(request.app.state.db, ums, app, pupil == "pin")
    resp = RedirectResponse(url, status_code=302)
    cfg = request.app.state.settings
    resp.set_cookie(COOKIE, login_id, max_age=su.LOGIN_MINUTES * 60, path=COOKIE_PATH, httponly=True, samesite="lax",
                    secure=cfg.public_url.startswith("https://"))
    return resp


@router.get("/auth/ums/sign-out")
def sign_out(request: Request, app: str = "editor"):
    """Sign out of the school account in this browser (Keycloak's own sign-out page), then back to Kerf's sign-in page. For
    someone whose sign-in did not work, e.g. because the browser was still signed in to another account."""
    ums = _ums(request)
    resp = RedirectResponse(ums.end_session_url(f"{request.app.state.settings.public_url}/sign-in?" + urlencode({"app": _app(app)})), status_code=303)
    resp.delete_cookie(COOKIE, path=COOKIE_PATH)
    return resp


@router.get("/auth/ums/callback")
def callback(request: Request):
    """Keycloak's redirect URI (register exactly <KERF_PUBLIC_URL>/api/v1/auth/ums/callback)."""
    ums = _ums(request)
    params = {k: v for k, v in request.query_params.items() if k in ("code", "state", "error")}
    try:
        out = su.callback(request.app.state.db, ums, request.app.state.settings, params, request.cookies.get(COOKIE))
    except su.SignInProblem as p:
        return _problem(p)
    return _done(request, out)


@router.post("/auth/ums/pick")
def pick(request: Request, login: str = Form(""), group: str = Form("")):
    ums = _ums(request)
    try:
        out = su.pick(request.app.state.db, ums, request.app.state.settings, login, group, request.cookies.get(COOKIE))
    except su.SignInProblem as p:
        return _problem(p)
    return _done(request, out)


@router.post("/auth/ums/redeem")
def redeem(request: Request, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """The sign-in page trades `{ticket}` for `{token, role, id, app, dataState, notices, expiresAt}`. The ticket works once, for two minutes."""
    ums = _ums(request)
    return su.redeem(request.app.state.db, request.app.state.settings, body.get("ticket"), ums)


@router.post("/auth/ums/notices/seen", status_code=204)
def notices_seen(request: Request, body: dict[str, Any] = Body(...)):
    """The sign-in page showed UMS's notices (from the redeem answer): `{ids}`. Kerf tells UMS and forgets them."""
    from ..security import bearer

    ums = _ums(request)
    token = bearer(request) or ""
    if not token.startswith("ku_"):
        raise ApiError(401, "unauthorized", su.GONE)
    su.notices_seen(request.app.state.db, ums, token, body.get("ids"))
    return Response(status_code=204)
