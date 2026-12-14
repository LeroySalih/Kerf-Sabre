"""Sign in with UMS (docs/AUTH-UMS.md): Keycloak code + PKCE, groups, context tokens, renewal, sign-out. No network: a fake Keycloak and UMS."""
from __future__ import annotations

import html
import json
import time
import urllib.parse
from datetime import timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import select

from kerf_server.app import create_app
from kerf_server.config import Settings
from kerf_server.db import utcnow
from kerf_server.models import School, Token, UmsSession
from kerf_server.ums import Unreachable, role_from_caps

from .conftest import auth

KC = "https://auth.test/realms/mrsalih"
UMS = "https://ums.test"
PUBLIC = "https://kerf.test"
G1, G2 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
PERSON = "aaaaaaaa-0000-0000-0000-000000000001"


def _key(kid: str):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid=kid, use="sig", alg="RS256")
    return key, jwk


KEY, JWK = _key("u1")


class FakeIdentity:
    """Keycloak's token and logout endpoints and the UMS API, as the Kerf Server sees them."""

    def __init__(self):
        self.groups = [{"group_id": G1, "name": "Westfield High", "kind": "school"}]
        self.caps = {G1: [{"r": "teacher", "school": "s1", "classes": []}], G2: [{"r": "pupil", "school": "s2", "classes": []}]}
        self.tier: str | None = "paid"
        self.features: dict = {}
        self.person = PERSON
        self.aud = "kerf-sabre"
        self.down = False
        self.refresh_refused = False
        self.calls: list[str] = []
        self.logouts: list[str] = []
        self.forms: list[dict] = []
        self.n = 0
        self.ent = "2026-12-01T00:00:00Z"
        self.data: str | None = None  # the context token's `data` claim (None: left out, as before Dec 5)
        self.groups_refusal: tuple[int, str] | None = None
        self.context_refusal: tuple[int, str] | None = None
        self.notices: list[dict] = []
        self.seen: list[list[str]] = []

    def mint(self, group: str, ttl: int = 900) -> str:
        now = int(time.time())
        claims = {"iss": UMS, "aud": self.aud, "sub": self.person, "acct": "acct-1", "grp": group, "caps": self.caps[group], "ent": self.ent,
                  "sid": "kc-session-1", "iat": now, "nbf": now, "exp": now + ttl, "jti": f"j{self.n}"}
        if self.data is not None:
            claims["data"] = self.data
        return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "u1", "typ": "at+jwt"})

    def __call__(self, method, url, headers, body):
        path = url.split("?")[0]
        self.calls.append(f"{method} {path}")
        if self.down:
            raise Unreachable("down")
        if path == f"{KC}/protocol/openid-connect/token":
            form = dict(urllib.parse.parse_qsl(body.decode()))
            self.forms.append(form)
            assert form["client_id"] == "kerf-sabre" and form["client_secret"] == "test-secret"
            if form["grant_type"] == "authorization_code":
                if form.get("code") != "good" or not form.get("code_verifier") or form["redirect_uri"] != f"{PUBLIC}/api/v1/auth/ums/callback":
                    return 400, {"error": "invalid_grant"}
            elif self.refresh_refused:
                return 400, {"error": "invalid_grant"}
            self.n += 1
            return 200, {"access_token": f"kc-access-{self.n}", "refresh_token": f"kc-refresh-{self.n}", "expires_in": 300}
        if path == f"{KC}/protocol/openid-connect/logout":
            self.logouts.append(dict(urllib.parse.parse_qsl(body.decode()))["refresh_token"])
            return 204, None
        if path == f"{UMS}/.well-known/jwks.json":
            return 200, {"keys": [JWK]}
        assert headers["Authorization"].startswith("Bearer ")
        if path == f"{UMS}/v1/me/groups" and self.groups_refusal:
            return self.groups_refusal[0], {"error": self.groups_refusal[1], "message": "Sam Jones may not..."}
        if path == f"{UMS}/v1/context" and self.context_refusal:
            return self.context_refusal[0], {"error": self.context_refusal[1]}
        if path == f"{UMS}/v1/me/notices/seen":
            assert headers["Authorization"].startswith("Bearer kc-access-")  # the Keycloak token, not a context token
            self.seen.append(json.loads(body)["ids"])
            return 204, None
        if path == f"{UMS}/v1/me/groups":
            return 200, {"groups": [dict(g, person_id=self.person, caps=self.caps.get(g["group_id"])) for g in self.groups]}
        if path == f"{UMS}/v1/context":
            return 200, {"context_token": self.mint(json.loads(body)["group_id"]), "token_type": "Bearer", "expires_in": 900,
                         "notices": self.notices}
        if path.endswith("/entitlements"):
            assert "app=kerf-sabre" in url
            return 200, {"subscription": None if self.tier is None else {"tier": self.tier, "plan_code": self.tier}, "features": self.features}
        if path == f"{UMS}/v1/me/person":
            return 200, {"id": self.person, "given_name": "Sam", "family_name": "Jones"}
        return 404, {"error": "not_found"}


@pytest.fixture()
def idp():
    return FakeIdentity()


@pytest.fixture()
def ums_settings(tmp_path) -> Settings:
    return Settings.from_env(data_dir=tmp_path / "data", auth_mode="planner", dino_signin=False, sso_issuer="", ums_enabled=True,
                             oidc_secret="test-secret", oidc_issuer=KC, ums_url=UMS, public_url=PUBLIC,
                             auto_approve_default=False)


@pytest.fixture()
def uapp(ums_settings, idp):
    app = create_app(ums_settings)
    app.state.ums.http = idp
    return app


@pytest.fixture()
def uc(uapp):
    with TestClient(uapp, base_url="https://kerf.test") as c:
        yield c


def go_to_keycloak(c, app="editor") -> dict[str, str]:
    r = c.get(f"/api/v1/auth/ums/start?app={app}", follow_redirects=False)
    assert r.status_code == 302
    loc = r.headers["location"]
    assert loc.startswith(f"{KC}/protocol/openid-connect/auth?")
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(loc).query))


def come_back(c, q, code="good"):
    return c.get(f"/api/v1/auth/ums/callback?code={code}&state={q['state']}", follow_redirects=False)


def ticket_of(r) -> str:
    assert r.status_code == 303, r.text
    loc = urllib.parse.urlsplit(r.headers["location"])
    assert loc.path == "/sign-in"
    return dict(urllib.parse.parse_qsl(loc.query))["ums"]


def sign_in(c, app="editor") -> str:
    r = come_back(c, go_to_keycloak(c, app))
    out = c.post("/api/v1/auth/ums/redeem", json={"ticket": ticket_of(r)})
    assert out.status_code == 200, out.text
    return out.json()["token"]


class TestTheWayIn:
    def test_config_offers_ums_and_not_dino(self, uc):
        cfg = uc.get("/api/v1/auth/config").json()
        assert cfg["ums"] == {"startUrl": "/api/v1/auth/ums/start"}
        assert cfg["sso"] is None

    def test_start_asks_keycloak_for_code_with_pkce(self, uc):
        q = go_to_keycloak(uc)
        assert q["client_id"] == "kerf-sabre" and q["response_type"] == "code" and q["scope"] == "openid"
        assert q["redirect_uri"] == "https://kerf.test/api/v1/auth/ums/callback"
        assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43 and q["state"]

    def test_one_group_signs_straight_in(self, uc, uapp, idp):
        token = sign_in(uc)
        assert token.startswith("ku_")
        me = uc.get("/api/v1/auth/me", headers=auth(token)).json()
        assert me["method"] == "ums" and me["role"] == "teacher" and me["id"] == PERSON
        assert me["name"] == "Sam Jones"  # read from UMS for this answer only
        with uapp.state.db.session() as s:
            school = s.scalar(select(School).where(School.ums_group_id == G1))
            from kerf_server.services_schools import plan_of
            from kerf_server.ums_live import school_name

            assert school is not None and school_name(school) == "Westfield High" and plan_of(school) == "paid"  # both UMS's, in memory
            assert me["school"] == school.id
            row = s.scalar(select(UmsSession))
            assert row.stage == "active" and "kc-refresh" not in (row.refresh_enc or "")  # stored encrypted
            assert s.scalar(select(Token).where(Token.method == "ums")).subject_id == PERSON
        # the code exchange used the client secret and the PKCE verifier
        assert idp.forms[0]["grant_type"] == "authorization_code" and idp.forms[0]["code_verifier"]

    def test_several_groups_show_a_picker(self, uc, idp):
        idp.groups.append({"group_id": G2, "name": "Al Noor <Riyadh>", "kind": "school"})
        idp.caps[G2] = [{"r": "school_admin", "school": "s2"}]
        r = come_back(uc, go_to_keycloak(uc, "admin"))
        assert r.status_code == 200 and "Choose your school" in r.text
        assert "Al Noor &lt;Riyadh&gt;" in r.text  # escaped
        login = r.text.split('name="login" value="')[1].split('"')[0]
        r2 = uc.post("/api/v1/auth/ums/pick", data={"login": login, "group": G2}, follow_redirects=False)
        out = uc.post("/api/v1/auth/ums/redeem", json={"ticket": ticket_of(r2)}).json()
        assert out["role"] == "admin" and out["app"] == "admin"

    def test_picking_a_group_not_offered_is_refused(self, uc, idp):
        idp.groups.append({"group_id": G2, "name": "Other", "kind": "school"})
        r = come_back(uc, go_to_keycloak(uc))
        login = r.text.split('name="login" value="')[1].split('"')[0]
        r2 = uc.post("/api/v1/auth/ums/pick", data={"login": login, "group": "33333333-3333-3333-3333-333333333333"}, follow_redirects=False)
        assert r2.status_code == 400

    def test_return_in_another_browser_is_refused(self, uc, uapp):
        q = go_to_keycloak(uc)
        with TestClient(uapp, base_url="https://kerf.test") as other:
            r = come_back(other, q)
        assert r.status_code == 400 and "another browser" in r.text

    def test_state_is_used_once(self, uc):
        q = go_to_keycloak(uc)
        ticket_of(come_back(uc, q))
        assert come_back(uc, q).status_code == 400

    def test_bad_code_is_refused(self, uc):
        assert come_back(uc, go_to_keycloak(uc), code="bad").status_code == 400

    def test_ticket_works_once(self, uc):
        t = ticket_of(come_back(uc, go_to_keycloak(uc)))
        assert uc.post("/api/v1/auth/ums/redeem", json={"ticket": t}).status_code == 200
        assert uc.post("/api/v1/auth/ums/redeem", json={"ticket": t}).status_code == 401

    def test_a_token_for_another_app_is_refused(self, uc, idp):
        idp.aud = "dino"
        assert come_back(uc, go_to_keycloak(uc)).status_code == 400

    def test_a_guardian_alone_cannot_use_kerf(self, uc, idp):
        idp.caps[G1] = [{"r": "guardian", "pupils": ["x"]}]
        r = come_back(uc, go_to_keycloak(uc))
        assert r.status_code == 400 and "no role" in r.text

    def test_no_group_offers_a_sign_out_of_the_school_account(self, uc, idp):
        idp.groups = []
        r = come_back(uc, go_to_keycloak(uc, "admin"))
        assert r.status_code == 400 and "not in a school or group" in r.text
        assert 'action="/api/v1/auth/ums/sign-out"' in r.text and 'name="app" value="admin"' in r.text and ">Sign out</button>" in r.text

    def test_sign_out_goes_to_keycloak_and_back_to_the_sign_in_page(self, uc):
        r = uc.get("/api/v1/auth/ums/sign-out?app=admin", follow_redirects=False)
        assert r.status_code == 303
        loc = urllib.parse.urlsplit(r.headers["location"])
        assert f"{loc.scheme}://{loc.netloc}{loc.path}" == f"{KC}/protocol/openid-connect/logout"
        q = dict(urllib.parse.parse_qsl(loc.query))
        assert q == {"client_id": "kerf-sabre", "post_logout_redirect_uri": f"{PUBLIC}/sign-in?app=admin"}

    def test_sign_out_only_goes_back_to_a_known_page(self, uc):
        r = uc.get("/api/v1/auth/ums/sign-out?app=https://evil.example", follow_redirects=False)
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.headers["location"]).query))
        assert q["post_logout_redirect_uri"] == f"{PUBLIC}/sign-in?app=editor"

    def test_pupil_of_a_school_not_on_kerf_is_turned_away(self, uc, idp):
        idp.caps[G1] = [{"r": "pupil", "school": "s1", "classes": []}]
        r = come_back(uc, go_to_keycloak(uc))
        assert r.status_code == 400 and "does not use Kerf yet" in r.text

    def test_a_linked_school_gets_its_people_and_plan(self, uc, uapp, idp):
        with uapp.state.db.session() as s:
            s.get(School, "main").ums_group_id = G1
        idp.caps[G1] = [{"r": "pupil", "school": "s1", "classes": []}]
        idp.tier = None  # no subscription in UMS: free
        token = sign_in(uc)
        me = uc.get("/api/v1/auth/me", headers=auth(token)).json()
        assert me["school"] == "main" and me["role"] == "pupil" and me["name"] is None and me["plan"] == "free"

    def test_dino_tokens_are_not_accepted_when_dino_is_off(self, uc):
        assert uc.get("/api/v1/auth/me", headers=auth("eyJa.b.c")).status_code == 401


class TestRefusalsSayWhy:
    """Each refusal UMS can give gets its own plain message, never UMS's own words (which may name someone)."""

    @pytest.mark.parametrize("code,words", [
        ("app_not_enabled", "hasn't switched on Kerf yet"),
        ("school_agreement_required", "hasn't finished setting up yet"),
        ("school_data_expired", "account has closed"),
        ("no_school", "isn't in a school that uses mr-salih.org apps"),
        ("signup_required", "isn't finished. Ask your teacher"),
        ("app_access_pending", "hasn't let your account in yet"),
        ("app_access_revoked", "no longer lets your account in"),
        ("account_not_active", "switched off"),
    ])
    def test_at_the_context(self, uc, idp, code, words):
        idp.context_refusal = (403, code)
        r = come_back(uc, go_to_keycloak(uc))
        assert r.status_code == 400 and words in html.unescape(r.text)

    @pytest.mark.parametrize("code,words", [("no_school", "isn't in a school"), ("signup_required", "isn't finished")])
    def test_at_the_groups(self, uc, idp, code, words):
        idp.groups_refusal = (403, code)
        r = come_back(uc, go_to_keycloak(uc))
        assert r.status_code == 400 and words in html.unescape(r.text) and "Sam Jones" not in r.text
        assert "sign up" not in r.text.lower() and "register" not in r.text.lower()  # never sent to a sign-up page

    def test_an_unknown_refusal_is_generic(self, uc, idp):
        idp.context_refusal = (403, "something_new")
        r = come_back(uc, go_to_keycloak(uc))
        assert r.status_code == 400 and "would not let you into that group" in r.text

    def test_at_renewal_the_session_ends_and_says_why(self, uc, uapp, idp):
        token = sign_in(uc)
        expire_context(uapp)
        idp.context_refusal = (403, "app_not_enabled")
        r = uc.get("/api/v1/auth/me", headers=auth(token))
        assert r.status_code == 401 and r.json()["code"] == "app_not_enabled" and "switched on Kerf" in r.json()["message"]
        assert uc.get("/api/v1/auth/me", headers=auth(token)).status_code == 401


class TestNotices:
    def test_shown_once_then_marked_seen(self, uc, idp, caplog):
        idp.notices = [{"id": "n1", "kind": "password_reset", "text": "Your teacher reset your password."}, {"id": "n2"}]
        r = come_back(uc, go_to_keycloak(uc))
        out = uc.post("/api/v1/auth/ums/redeem", json={"ticket": ticket_of(r)}).json()
        assert out["notices"] == [{"id": "n1", "text": "Your teacher reset your password."}]  # one without text is dropped
        token = out["token"]
        assert uc.post("/api/v1/auth/ums/notices/seen", json={"ids": ["n1", "not-mine"]}, headers=auth(token)).status_code == 204
        assert idp.seen == [["n1"]]
        # forgotten here once seen; nothing was logged
        assert uc.post("/api/v1/auth/ums/notices/seen", json={"ids": ["n1"]}, headers=auth(token)).status_code == 204
        assert idp.seen == [["n1"]]
        assert "reset your password" not in caplog.text

    def test_never_stored(self, uc, uapp, idp):
        idp.notices = [{"id": "n1", "text": "Your teacher reset your password."}]
        sign_in(uc)
        with uapp.state.db.session() as s:
            row = s.scalar(select(UmsSession))
            assert "reset" not in repr({c.name: getattr(row, c.name) for c in UmsSession.__table__.columns})

    def test_no_notices(self, uc, idp):
        r = come_back(uc, go_to_keycloak(uc))
        assert uc.post("/api/v1/auth/ums/redeem", json={"ticket": ticket_of(r)}).json()["notices"] == []

    def test_needs_a_ums_session(self, uc):
        assert uc.post("/api/v1/auth/ums/notices/seen", json={"ids": ["n1"]}).status_code == 401


class TestDataState:
    @pytest.mark.parametrize("claim,state", [(None, "active"), ("active", "active"), ("pilot", "active"), ("none", "none"),
                                             ("read_only", "read_only"), ("weird", "active")])
    def test_from_the_token(self, uc, idp, claim, state):
        idp.data = claim
        token = sign_in(uc)
        assert uc.get("/api/v1/auth/me", headers=auth(token)).json()["dataState"] == state

    def test_follows_renewal(self, uc, uapp, idp):
        token = sign_in(uc)
        idp.data = "read_only"
        expire_context(uapp)
        assert uc.get("/api/v1/auth/me", headers=auth(token)).json()["dataState"] == "read_only"


class TestPlanFeaturesFromUms:
    def test_the_kerf_plan_features_and_limits_come_from_ums_and_are_not_stored(self, uc, uapp, idp):
        from kerf_server.services_terms import UMS_PLANS

        idp.tier, idp.features = "free", {"laser": True, "activities": False, "filesPerPupil": 5, "somethingElse": 1}
        try:
            me = uc.get("/api/v1/auth/me", headers=auth(sign_in(uc))).json()
            assert me["features"] == {"laser": True, "activities": False} and me["limits"]["filesPerPupil"] == 5
            with uapp.state.db.session() as s:
                school = s.get(School, me["school"])
                assert "somethingElse" not in repr({c.name: getattr(school, c.name) for c in School.__table__.columns})  # memory only
        finally:
            UMS_PLANS.clear()


def expire_context(uapp):
    with uapp.state.db.session() as s:
        s.scalar(select(UmsSession)).context_exp = utcnow() - timedelta(seconds=1)


class TestStayingIn:
    def test_renews_with_the_refresh_token(self, uc, uapp, idp):
        token = sign_in(uc)
        before = len(idp.forms)
        assert uc.get("/api/v1/auth/me", headers=auth(token)).status_code == 200
        assert len(idp.forms) == before  # fresh: no renewal
        expire_context(uapp)
        idp.caps[G1] = [{"r": "school_admin", "school": "s1"}]
        assert uc.get("/api/v1/auth/me", headers=auth(token)).json()["role"] == "admin"  # roles follow UMS
        assert idp.forms[-1]["grant_type"] == "refresh_token"

    def test_refused_refresh_ends_the_session(self, uc, uapp, idp):
        token = sign_in(uc)
        expire_context(uapp)
        idp.refresh_refused = True
        assert uc.get("/api/v1/auth/me", headers=auth(token)).status_code == 401
        idp.refresh_refused = False
        assert uc.get("/api/v1/auth/me", headers=auth(token)).status_code == 401  # gone for good
        with uapp.state.db.session() as s:
            assert s.scalar(select(Token).where(Token.method == "ums")).revoked

    def test_ums_down_keeps_a_valid_session_then_says_503(self, uc, uapp, idp):
        token = sign_in(uc)
        with uapp.state.db.session() as s:
            s.scalar(select(UmsSession)).context_exp = utcnow() + timedelta(seconds=30)  # inside the renewal minute
        idp.down = True
        assert uc.get("/api/v1/auth/me", headers=auth(token)).status_code == 200
        expire_context(uapp)
        assert uc.get("/api/v1/auth/me", headers=auth(token)).status_code == 503

    def test_sign_out_ends_the_keycloak_session(self, uc, idp):
        token = sign_in(uc)
        assert uc.post("/api/v1/auth/logout", headers=auth(token)).status_code == 204
        assert idp.logouts and idp.logouts[0].startswith("kc-refresh")
        assert uc.get("/api/v1/auth/me", headers=auth(token)).status_code == 401


def test_role_from_caps():
    assert role_from_caps([{"r": "teacher"}, {"r": "group_admin"}]) == "admin"
    assert role_from_caps([{"r": "guardian"}, {"r": "teacher"}]) == "teacher"
    assert role_from_caps([{"r": "technician"}]) == "technician"
    assert role_from_caps([{"r": "pupil"}]) == "pupil"
    assert role_from_caps([{"r": "guardian"}]) is None
    assert role_from_caps("nonsense") is None


def test_ums_needs_secret_and_public_url(tmp_path):
    with pytest.raises(ValueError):
        create_app(Settings.from_env(data_dir=tmp_path, auth_mode="pins", ums_enabled=True, oidc_secret="", public_url=PUBLIC))
    with pytest.raises(ValueError):
        create_app(Settings.from_env(data_dir=tmp_path, auth_mode="pins", ums_enabled=True, oidc_secret="x", public_url=""))


def test_dino_flag_turns_dino_off(tmp_path):
    s = Settings.from_env(data_dir=tmp_path, auth_mode="planner", sso_issuer="https://dino.example.org", dino_signin=False)
    assert not s.sso_enabled
    assert Settings.from_env(data_dir=tmp_path, auth_mode="planner", sso_issuer="https://dino.example.org").sso_enabled


def test_tickets_and_codes_never_reach_the_access_log():
    import logging

    from kerf_server.app import HideLinks

    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s "%s"', ("1.2.3.4", "GET /api/v1/auth/ums/callback?code=SECRET&state=S2"), None)
    HideLinks().filter(rec)
    assert "SECRET" not in rec.args[1] and "S2" not in rec.args[1]
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, "%s", ("GET /sign-in?ums=TICKET&app=editor",), None)
    HideLinks().filter(rec)
    assert "TICKET" not in rec.args[0] and "app=editor" in rec.args[0]
