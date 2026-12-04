"""Sign in with the school identity service (UMS, at ums.mr-salih.org). Design: docs/AUTH-UMS.md.

1. The browser goes to `GET /api/v1/auth/ums/start`; the server sends it to Keycloak (OIDC authorization code + PKCE S256, scope `openid`).
2. Keycloak returns to `GET /api/v1/auth/ums/callback`. The server trades the code (with the client secret), asks UMS for the person's
   groups (`GET /v1/me/groups`), shows a picker when there are several, and asks for a context token (`POST /v1/context`).
3. The context token (RS256, 15 minutes, `aud` kerf-sabre) is checked against UMS's JWKS (iss, aud, exp, nbf) and turned into a Kerf
   role in a Kerf school. The sign-in page gets a one-time ticket and trades it for a Kerf session token (`ku_...`).
4. On each request the server renews the context token with the Keycloak refresh token a minute before it runs out.

The Keycloak refresh token and the context token are kept on the server only, encrypted with a key made from the client secret.
Nothing here logs a token, a name or an email: only IDs and error types.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from cryptography.fernet import Fernet, InvalidToken
from jwt.algorithms import RSAAlgorithm

from .config import Settings
from .errors import ApiError

log = logging.getLogger("kerf.ums")

LEEWAY_S = 30
KEY_TTL_S = 300
UNKNOWN_KID_REFETCH_S = 30
RENEW_BEFORE_S = 60  # renew the context token when it has less than this left
LOGIN_MINUTES = 10  # from leaving for Keycloak to choosing a group
TICKET_SECONDS = 120  # the sign-in page trades its ticket within this
ID_OK = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
TOKEN_PREFIX = "ku_"


class UmsError(Exception):
    """UMS or Keycloak answered, and said no. `status` is the HTTP status, `code` their error code (never their message, which may name someone)."""

    def __init__(self, status: int, code: str):
        super().__init__(f"{status} {code}")
        self.status, self.code = status, code


class Unreachable(Exception):
    """The network, a timeout or a 5xx: try again later."""


# --- HTTP (one function, so tests can swap it) ---------------------------------------------------------------------------------------

Http = Callable[[str, str, dict[str, str], bytes | None], tuple[int, Any]]


def _http(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, Any]:
    req = urllib.request.Request(url, data=body, method=method, headers={"Accept": "application/json", "User-Agent": "kerf-server", **headers})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:  # noqa: S310 (operator-configured https URL)
            raw = r.read()
            return r.status, (json.loads(raw.decode()) if raw else None)
    except urllib.error.HTTPError as e:
        try:
            doc = json.loads(e.read().decode() or "null")
        except Exception:
            doc = None
        return e.code, doc
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Unreachable(type(e).__name__) from e


def _error_code(doc: Any) -> str:
    if isinstance(doc, dict) and isinstance(doc.get("error"), str):
        return doc["error"][:64]
    return "error"


# --- small helpers ---------------------------------------------------------------------------------------------------------------------

def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def pkce_challenge(verifier: str) -> str:
    return b64url(hashlib.sha256(verifier.encode()).digest())


def utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def role_from_caps(caps: Any) -> str | None:
    """A Kerf role from the context token's capacities: school_admin or group_admin > teacher > technician > pupil.
    A guardian alone cannot use Kerf (None)."""
    have = {c.get("r") for c in caps if isinstance(c, dict)} if isinstance(caps, list) else set()
    if have & {"school_admin", "group_admin"}:
        return "admin"
    for r in ("teacher", "technician", "pupil"):
        if r in have:
            return r
    return None


class Ums:
    """Talks to Keycloak and UMS for one Kerf Server, and checks UMS context tokens."""

    def __init__(self, cfg: Settings, http: Http | None = None, clock: Callable[[], float] = time.time):
        self.cfg = cfg
        self.http = http or _http
        self.clock = clock
        self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"kerf-ums-store:" + cfg.oidc_secret.encode()).digest()))
        self._keys: dict[str, Any] = {}
        self._fetched_at: float | None = None
        self._last_attempt: float | None = None
        self._key_lock = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()

    # storage of secrets
    def seal(self, text: str | None) -> str | None:
        return None if text is None else self._fernet.encrypt(text.encode()).decode()

    def unseal(self, blob: str | None) -> str | None:
        if not blob:
            return None
        try:
            return self._fernet.decrypt(blob.encode()).decode()
        except InvalidToken:  # the client secret changed: the session cannot be renewed
            return None

    def lock_for(self, sid: str) -> threading.Lock:
        with self._locks_lock:
            if len(self._locks) > 5000:
                self._locks = {k: v for k, v in self._locks.items() if v.locked()}
            return self._locks.setdefault(sid, threading.Lock())

    # Keycloak
    def authorize_url(self, state: str, challenge: str) -> str:
        q = {"response_type": "code", "client_id": self.cfg.oidc_client_id, "redirect_uri": self.cfg.ums_redirect_uri, "scope": "openid",
             "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
        return f"{self.cfg.oidc_issuer}/protocol/openid-connect/auth?{urllib.parse.urlencode(q)}"

    def _token(self, form: dict[str, str]) -> dict[str, Any]:
        form = {**form, "client_id": self.cfg.oidc_client_id, "client_secret": self.cfg.oidc_secret}
        status, doc = self.http("POST", f"{self.cfg.oidc_issuer}/protocol/openid-connect/token",
                                {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(form).encode())
        if status >= 500:
            raise Unreachable(f"keycloak {status}")
        if status != 200 or not isinstance(doc, dict) or not isinstance(doc.get("access_token"), str):
            raise UmsError(status, _error_code(doc))
        return doc

    def exchange_code(self, code: str, verifier: str) -> dict[str, Any]:
        return self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": self.cfg.ums_redirect_uri, "code_verifier": verifier})

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def logout(self, refresh_token: str) -> None:
        """End the Keycloak session (UMS then refuses to renew any context for it). Best effort."""
        form = {"client_id": self.cfg.oidc_client_id, "client_secret": self.cfg.oidc_secret, "refresh_token": refresh_token}
        try:
            self.http("POST", f"{self.cfg.oidc_issuer}/protocol/openid-connect/logout",
                      {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(form).encode())
        except Unreachable:
            pass

    # UMS
    def _ums(self, method: str, path: str, token: str, body: dict[str, Any] | None = None) -> Any:
        headers = {"Authorization": f"Bearer {token}"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        status, doc = self.http(method, f"{self.cfg.ums_url}{path}", headers, json.dumps(body).encode() if body is not None else None)
        if status >= 500:
            raise Unreachable(f"ums {status}")
        if status >= 400:
            raise UmsError(status, _error_code(doc))
        return doc

    def my_groups(self, access_token: str) -> list[dict[str, Any]]:
        """`[{group_id, name}]`: the groups where this account has an active person. Only ids and group names are kept."""
        doc = self._ums("GET", "/v1/me/groups", access_token)
        rows = doc.get("groups") if isinstance(doc, dict) else None
        out = []
        for g in rows if isinstance(rows, list) else []:
            gid = g.get("group_id") if isinstance(g, dict) else None
            if isinstance(gid, str) and 0 < len(gid) <= 64:
                name = g.get("name") if isinstance(g.get("name"), str) else ""
                out.append({"group_id": gid, "name": (name.strip() or "Your group")[:128]})
        return out

    def context(self, access_token: str, group_id: str) -> str:
        doc = self._ums("POST", "/v1/context", access_token, {"group_id": group_id})
        tok = doc.get("context_token") if isinstance(doc, dict) else None
        if not isinstance(tok, str):
            raise UmsError(502, "no_context_token")
        return tok

    def entitlements(self, context_token: str, group_id: str) -> dict[str, Any]:
        return self._ums("GET", f"/v1/groups/{urllib.parse.quote(group_id, safe='')}/entitlements?app={urllib.parse.quote(self.cfg.ums_audience)}", context_token)

    def person(self, context_token: str) -> dict[str, Any]:
        return self._ums("GET", "/v1/me/person", context_token)

    # context tokens
    def _refresh_keys(self) -> None:
        self._last_attempt = self.clock()
        status, doc = self.http("GET", f"{self.cfg.ums_url}/.well-known/jwks.json", {}, None)
        if status != 200 or not isinstance(doc, dict):
            raise Unreachable(f"jwks {status}")
        keys: dict[str, Any] = {}
        for jwk in doc.get("keys", []):
            if isinstance(jwk, dict) and jwk.get("kty") == "RSA" and jwk.get("kid") and jwk.get("use", "sig") == "sig":
                keys[jwk["kid"]] = RSAAlgorithm.from_jwk(json.dumps(jwk))
        if not keys:
            raise Unreachable("the UMS key set has no RSA signing keys")
        self._keys, self._fetched_at = keys, self.clock()

    def _key_for(self, kid: str) -> Any:
        with self._key_lock:
            now = self.clock()
            fresh = self._fetched_at is not None and now - self._fetched_at < KEY_TTL_S
            if fresh and kid in self._keys:
                return self._keys[kid]
            if self._last_attempt is None or now - self._last_attempt >= UNKNOWN_KID_REFETCH_S or not fresh:
                try:
                    self._refresh_keys()
                except Unreachable as e:
                    log.warning("could not fetch the UMS signing keys: %s", e)
                    if kid in self._keys:
                        return self._keys[kid]  # an old key beats locking everyone out during a short outage
                    raise
            if kid not in self._keys:
                raise UmsError(401, "unknown_key")
            return self._keys[kid]

    def verify(self, token: str) -> dict[str, Any]:
        """The context token's claims, checked: RS256, a UMS key, iss, aud, exp, nbf, and a sane `sub` and `grp`. Raises UmsError(401)."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise UmsError(401, "bad_token") from None
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise UmsError(401, "bad_token")
        key = self._key_for(header["kid"])
        try:
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.cfg.ums_audience, issuer=self.cfg.ums_url, leeway=LEEWAY_S,
                                options={"require": ["exp", "nbf", "iss", "aud", "sub"]})
        except jwt.PyJWTError as e:
            log.info("UMS context token refused: %s", type(e).__name__)
            raise UmsError(401, "bad_token") from None
        sub, grp = claims.get("sub"), claims.get("grp")
        if not isinstance(sub, str) or not 0 < len(sub) <= 64 or not set(sub) <= ID_OK:
            raise UmsError(401, "bad_sub")
        if not isinstance(grp, str) or not 0 < len(grp) <= 64:
            raise UmsError(401, "bad_grp")
        return claims


def new_session_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def deadline(minutes: float = 0, seconds: float = 0) -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=minutes, seconds=seconds)
