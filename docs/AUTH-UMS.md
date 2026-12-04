# Sign in with the school identity service (UMS)

Status: built (shared 0.2.49), behind settings. DINO sign-in stays behind `KERF_DINO_SIGNIN` until UMS sign-in is tested on the live
server, then DINO sign-in is removed. UMS design: github.com/LeroySalih/dino-ums, `docs/design/02-auth-and-tokens.md` and `03-api.md`.

## How it works

```
Browser ──GET /api/v1/auth/ums/start?app=editor|admin──> Kerf Server ──302──> Keycloak (code + PKCE S256, scope openid)
Keycloak ──302 /api/v1/auth/ums/callback?code&state──> Kerf Server
   Kerf Server ──code + verifier + client secret──> Keycloak token endpoint  (access + refresh token)
   Kerf Server ──GET /v1/me/groups (Keycloak token)──> UMS                   one group: use it; several: show a picker
   Kerf Server ──POST /v1/context {group_id}──> UMS                          15-minute RS256 context token, aud kerf-sabre
   Kerf Server checks it against https://ums.mr-salih.org/.well-known/jwks.json (iss, aud, exp, nbf)
Kerf Server ──303 /sign-in?ums=<ticket>&app=…──> Browser ──POST /api/v1/auth/ums/redeem {ticket}──> {token: "ku_…"}
```

- **The server is the OIDC client** (Keycloak client `kerf-sabre`, confidential, secret in `KERF_SABRE_OIDC_SECRET`). The Keycloak
  refresh token and the context token are stored in `ums_sessions`, encrypted with a key made from the client secret, and never sent to
  the browser. The browser holds only a Kerf session token (`ku_…`), kept for the tab like the other Kerf sign-ins.
- **Renewal**: on any request whose context token has under a minute left, the server uses the refresh token at Keycloak and asks UMS
  for a new context token (`POST /v1/context`). Roles and the plan follow UMS from then on. Keycloak or UMS refusing ends the session
  (401); UMS unreachable keeps it while the current context token lasts, then 503.
- **Who**: `sub` (the UMS person_id) is the person's Kerf ID; all their data is keyed on it. UMS kept DINO's user ids as person ids, so
  people who signed in with DINO keep their files. `grp` picks the Kerf school (`School.ums_group_id`). `caps` gives the role:
  `school_admin` or `group_admin` = admin, then `teacher`, `technician`, `pupil`; a guardian alone cannot use Kerf.
- **New groups**: a teacher or admin of a UMS group with no Kerf school makes a free one (named after the group) while
  `KERF_REGISTRATION` is on. Pupils of such a group are told their school does not use Kerf yet.
- **Plan**: read from UMS (`GET /v1/groups/{grp}/entitlements?app=kerf-sabre`, `subscription.tier`, no subscription = free) at sign-in
  and whenever the context token's `ent` changes, and written to `School.plan`. Kerf has no billing logic. **Before linking a school,
  put its UMS group on the right plan**, or it becomes free at the next sign-in.
- **Names**: never stored by Kerf for UMS sign-ins. Staff see their own name, read from UMS (`GET /v1/me/person`) for that answer only.
  Logs carry person IDs, school IDs and error codes only.
- **Sign-out** (`POST /auth/logout`) revokes the Kerf token and ends the Keycloak session, so UMS stops renewing it.
- **One browser**: `/start` sets a ten-minute HttpOnly cookie that the callback and the picker must present (login CSRF).
- **Data residency**: identity data stays in UMS in Saudi Arabia. Kerf keeps IDs, the encrypted tokens and the school's plan.

## Settings (`server/deploy/.env`)

| Variable | Default | |
|---|---|---|
| `KERF_SABRE_OIDC_SECRET` | | Keycloak client secret (Credentials tab). Setting it turns UMS sign-in on. Never commit it. |
| `KERF_PUBLIC_URL` | | Required: `https://kerf.mr-salih.org`. The callback address is built from it. |
| `KERF_UMS` | on when the secret is set | `false` hides UMS sign-in again. |
| `KERF_DINO_SIGNIN` | `true` | `false` turns DINO sign-in off (and `KERF_SSO_ISSUER` is then not needed). |
| `KERF_OIDC_ISSUER` | `https://auth.mr-salih.org/realms/mrsalih` | |
| `KERF_OIDC_CLIENT_ID` | `kerf-sabre` | |
| `KERF_UMS_URL` | `https://ums.mr-salih.org` | Also the context token's `iss`. |
| `KERF_UMS_AUDIENCE` | `kerf-sabre` | The app code in UMS's `UMS_APPS`. |

Keycloak client: valid redirect URI exactly `https://kerf.mr-salih.org/api/v1/auth/ums/callback`; post-logout redirect URI
`https://kerf.mr-salih.org/*` can stay (Kerf ends sessions server-side and does not use a browser logout redirect).

## Existing users: `kerf-admin ums-migrate`

Re-keys Kerf people to UMS person_ids. Dry run unless `--apply`; re-runnable (done moves are recorded in `ums_migrations`); prints IDs and
counts only. Matches, in order: the Kerf ID is already a UMS person_id (DINO people); a DINO user id (the Kerf ID, or the DINO identity
linked to it) in the map; the SHA-256 of a Kerf staff account's lower-cased email. A target ID Kerf already uses for someone else is a
conflict and is left alone, as is one email hash with several UMS people.

1. On the UMS server (Saudi Arabia), export the map. It has ids and email **hashes** only, never an email:

   ```sh
   cd /opt/dino-ums/deploy
   docker compose exec -T postgres psql -q -U postgres -d ums -v ON_ERROR_STOP=1 > ~/ums-map.csv <<'SQL'
   copy (select p.id::text as person_id, p.id::text as dino_user_id,
                coalesce(encode(sha256(convert_to(lower(a.email::text), 'UTF8')), 'hex'), '') as email_sha256, p.group_id::text as group_id
           from person p join account a on a.id = p.account_id
          where p.status = 'active' and p.group_id = '<group id>') to stdout with csv header;
   SQL
   chmod 600 ~/ums-map.csv
   ```

2. Copy `ums-map.csv` to the Kerf server and dry-run, linking the school to its UMS group:

   ```sh
   docker compose -f docker-compose.cloudflare.yml exec -T kerf kerf-admin ums-migrate --map - --link <school>=<group id> < ums-map.csv
   ```

3. Read the output, then run the same with `--apply`. Delete `ums-map.csv` afterwards.

If someone signed in with UMS before the school was linked, Kerf made a new, empty school for the group. `--link` removes that
empty school and takes the group over (it refuses if that school has any classes, files, lasers or staff). People signed in to it
are signed out and land in the right school when they sign in again.

## Removing DINO sign-in (after UMS is tested)

Set `KERF_DINO_SIGNIN=false`, check, then delete `sso.py`'s DINO parts, the `dino` sign-in method and its Editor code (`sso.ts`) in a
later change.
