"""Settings, read from KERF_* environment variables so the same code runs on a laptop, in Docker and on the VPS."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _find_shared() -> Path:
    """The folder holding the JSON schemas: KERF_SHARED_DIR, else ../shared next to this repo, else ./shared."""
    env = os.environ.get("KERF_SHARED_DIR")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "shared" / "job.schema.json").exists():
            return parent / "shared"
    return Path("shared")


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path("data")
    database_url: str = ""
    shared_dir: Path = field(default_factory=_find_shared)
    #: Directory with the built Editor (editor/dist). When it exists the server also serves the website at "/", the Editor at "/editor/" (webpages.py).
    editor_dist: Path | None = None
    #: The portable Cutter zip made by cutter/build_cutter.py. None: use cutter/build/kerf-cutter.zip next to the repo's shared/ folder if it exists.
    cutter_zip: Path | None = None
    #: A pupil's new send replaces their earlier files that are still waiting (they go to the back of the queue). Turn off to let a pupil have several waiting at once.
    replace_old_sends: bool = True
    #: The school that DINO (planner-004) sign-ins belong to on this server; that school's admins can switch DINO off.
    sso_school: str = "main"
    #: Kerf's registrations with Google and Microsoft (set by the site admin). Empty: those methods cannot be turned on yet.
    google_client_id: str = ""
    microsoft_client_id: str = ""
    #: DINO user IDs (`sub`) of the site admins: they may use the Platform site (all schools, plans). Never a school role.
    site_admins: tuple[str, ...] = ()
    #: The school's auto-approve switch when it has never been set (and for new schools). On: every new file goes straight to the queue.
    auto_approve_default: bool = True
    #: Submitted jobs wait for a teacher. Turn off to send them straight to the station queue.
    require_approval: bool = True
    #: A job must have been framed on a station (laser off) shortly before it can run there.
    require_frame: bool = True
    frame_valid_minutes: int = 30
    #: "block": an open path on the Cut layer rejects the job. "warn": it is cut as drawn, with a warning.
    open_cut_paths: str = "block"
    max_upload_mb: int = 20
    #: Seconds a run_job may wait for the Cutter's answer before the job returns to the queue.
    ack_timeout_s: float = 20.0
    cors_origins: tuple[str, ...] = ()
    #: How long a class-login session lasts.
    session_hours: float = 10.0
    #: Wrong PINs in a row before a pupil is locked out, and for how long.
    login_max_failures: int = 5
    login_lockout_minutes: float = 5.0
    #: Failed logins allowed from one address in `login_ip_window_s` before it is slowed down.
    login_ip_failures: int = 30
    login_ip_window_s: float = 300.0
    #: How people sign in. "planner" (what a running server uses): planner-004 (DINO) sign-in only; the only stored tokens left are the
    #: Cutter's station token and the platform owner's. "pins" and "both" (class code + PIN and tokens) exist for tests and offline development only.
    auth_mode: str = "pins"
    #: planner-004's public origin (the JWT `iss`), e.g. https://dino.mr-salih.org. Required unless auth_mode is "pins".
    sso_issuer: str = ""
    sso_audience: str = "kerf-sabre"
    #: Where the signing keys are published. Empty: <issuer>/oauth/jwks.
    sso_jwks_url: str = ""
    sso_client_editor: str = "kerf-editor"
    sso_client_admin: str = "kerf-admin"
    #: What Editor and Admin ask DINO for at sign-in. DINO refuses the whole sign-in (invalid_scope) if a client is not allowed one of them.
    sso_scopes: str = "profile groups"
    #: MCP (read-only tools for staff: submitted files, the queue, station status) at POST /mcp. Off unless asked for.
    mcp_enabled: bool = False
    #: This server's public origin (https://kerf.example.org). The MCP resource is <public_url>/mcp; DINO binds MCP tokens to it.
    public_url: str = ""
    #: Resend API key for Kerf's emails (sign-in links, invites). Env `RESEND_API` (or `KERF_RESEND_API_KEY`). Empty: emails are
    #: kept in memory (`app.state.outbox`) instead of sent, for development and tests.
    resend_api_key: str = ""
    email_from: str = "Kerf <kerf-no-reply@mr-salih.org>"
    #: Free schools may register themselves at /register (`POST /auth/register`). Off: `403 registration_closed` and the page says so.
    registration: bool = True
    #: Kerf's own address: when set, one line (school name and ID, never the person's email) is emailed here when a school registers.
    admin_email: str = ""
    #: The `aud` an MCP token must carry. Empty: the MCP resource URL (<public_url>/mcp).
    mcp_audience: str = ""
    log_max_bytes: int = 5_000_000
    log_backups: int = 5
    #: Sign in with the school identity service (UMS, docs/AUTH-UMS.md): OIDC code + PKCE against Keycloak, then a UMS context token.
    #: On when the client secret is set, unless KERF_UMS says otherwise. Needs public_url (the callback address is built from it).
    ums_enabled: bool = False
    oidc_issuer: str = "https://auth.mr-salih.org/realms/mrsalih"
    oidc_client_id: str = "kerf-sabre"
    #: Keycloak client secret. Env KERF_SABRE_OIDC_SECRET; never commit it or log it.
    oidc_secret: str = ""
    ums_url: str = "https://ums.mr-salih.org"
    #: The `aud` UMS puts in Kerf's context tokens (the app code registered in UMS_APPS).
    ums_audience: str = "kerf-sabre"
    #: DINO (planner-004) sign-in, kept behind this flag until UMS sign-in is tested; then it is removed. KERF_DINO_SIGNIN=false turns it off.
    dino_signin: bool = True

    @property
    def sso_enabled(self) -> bool:
        """DINO (planner-004) sign-in."""
        return self.auth_mode in ("planner", "both") and self.dino_signin

    @property
    def ums_redirect_uri(self) -> str:
        """The exact callback address registered on the Keycloak client."""
        return f"{self.public_url}/api/v1/auth/ums/callback"

    @property
    def mcp_resource(self) -> str:
        return f"{self.public_url}/mcp" if self.public_url else ""

    @property
    def mcp_aud(self) -> str:
        return self.mcp_audience or self.mcp_resource

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data_dir / 'kerf.db').resolve()}"

    @staticmethod
    def from_env(**overrides) -> "Settings":
        e = os.environ
        dist = e.get("KERF_EDITOR_DIST")
        base = Settings(
            data_dir=Path(e.get("KERF_DATA_DIR", "data")),
            database_url=e.get("KERF_DATABASE_URL", ""),
            editor_dist=Path(dist) if dist else None,
            cutter_zip=Path(e["KERF_CUTTER_ZIP"]) if e.get("KERF_CUTTER_ZIP") else None,
            replace_old_sends=_bool(e.get("KERF_REPLACE_OLD_SENDS"), True),
            auto_approve_default=_bool(e.get("KERF_AUTO_APPROVE"), True),
            sso_school=e.get("KERF_SSO_SCHOOL", "main").strip() or "main",
            google_client_id=e.get("KERF_GOOGLE_CLIENT_ID", "").strip(),
            microsoft_client_id=e.get("KERF_MICROSOFT_CLIENT_ID", "").strip(),
            site_admins=tuple(x.strip() for x in e.get("KERF_SITE_ADMINS", "").split(",") if x.strip()),
            require_approval=_bool(e.get("KERF_REQUIRE_APPROVAL"), True),
            require_frame=_bool(e.get("KERF_REQUIRE_FRAME"), True),
            frame_valid_minutes=int(e.get("KERF_FRAME_VALID_MINUTES", "30")),
            open_cut_paths=e.get("KERF_OPEN_CUT_PATHS", "block"),
            max_upload_mb=int(e.get("KERF_MAX_UPLOAD_MB", "20")),
            ack_timeout_s=float(e.get("KERF_ACK_TIMEOUT_S", "20")),
            session_hours=float(e.get("KERF_SESSION_HOURS", "10")),
            login_max_failures=int(e.get("KERF_LOGIN_MAX_FAILURES", "5")),
            login_lockout_minutes=float(e.get("KERF_LOGIN_LOCKOUT_MINUTES", "5")),
            auth_mode=e.get("KERF_AUTH_MODE", "planner").strip().lower(),
            sso_issuer=e.get("KERF_SSO_ISSUER", "").strip().rstrip("/"),
            sso_audience=e.get("KERF_SSO_AUDIENCE", "kerf-sabre"),
            sso_jwks_url=e.get("KERF_SSO_JWKS_URL", "").strip(),
            sso_client_editor=e.get("KERF_SSO_CLIENT_EDITOR", "kerf-editor"),
            sso_client_admin=e.get("KERF_SSO_CLIENT_ADMIN", "kerf-admin"),
            sso_scopes=" ".join(e.get("KERF_SSO_SCOPES", "profile groups").split()),
            mcp_enabled=_bool(e.get("KERF_MCP"), False),
            public_url=e.get("KERF_PUBLIC_URL", "").strip().rstrip("/"),
            resend_api_key=(e.get("RESEND_API") or e.get("KERF_RESEND_API_KEY") or "").strip(),
            email_from=e.get("KERF_EMAIL_FROM", "Kerf <kerf-no-reply@mr-salih.org>").strip(),
            registration=_bool(e.get("KERF_REGISTRATION"), True),
            admin_email=e.get("KERF_ADMIN_EMAIL", "").strip(),
            mcp_audience=e.get("KERF_MCP_AUDIENCE", "").strip(),
            cors_origins=tuple(o.strip() for o in e.get("KERF_CORS_ORIGINS", "").split(",") if o.strip()),
            ums_enabled=_bool(e.get("KERF_UMS"), bool(e.get("KERF_SABRE_OIDC_SECRET", "").strip())),
            oidc_issuer=e.get("KERF_OIDC_ISSUER", "https://auth.mr-salih.org/realms/mrsalih").strip().rstrip("/"),
            oidc_client_id=e.get("KERF_OIDC_CLIENT_ID", "kerf-sabre").strip(),
            oidc_secret=e.get("KERF_SABRE_OIDC_SECRET", "").strip(),
            ums_url=e.get("KERF_UMS_URL", "https://ums.mr-salih.org").strip().rstrip("/"),
            ums_audience=e.get("KERF_UMS_AUDIENCE", "kerf-sabre").strip(),
            dino_signin=_bool(e.get("KERF_DINO_SIGNIN"), True),
        )
        return replace_settings(base, **overrides) if overrides else base


def replace_settings(s: Settings, **overrides) -> Settings:
    from dataclasses import replace

    return replace(s, **overrides)
