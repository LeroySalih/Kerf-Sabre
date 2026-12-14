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
`https://kerf.mr-salih.org/*` is needed: Kerf ends sessions server-side on sign-out, but the **Sign out** button on the "Sign-in did not work" page sends the browser to Keycloak's sign-out page (`/api/v1/auth/ums/sign-out`), which comes back to `/sign-in`. The preview (kerf-preview.mr-salih.org) uses the same client with its own three addresses.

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

3. Read the output (ids and counts only). Show the counts to the owner before anything is applied.

4. Pupils on Kerf's own group codes never had a DINO account, so they show as "not found in UMS". Their school (or the owner) pairs
   each Kerf pupil ID with the pupil's UMS person_id (the UMS admin lists people as id plus first name and initial), in a CSV
   `kerf_id,person_id`, and the dry run is repeated with `--pairs pairs.csv` (or `--pair P001=<person_id>`, repeatable). A pair wins
   over any other match; a pair onto a person_id that is not in the map is refused and stays unmatched.

5. When the owner agrees, run the same with `--apply --export-unmatched /data/unmatched`. Each person still unmatched gets a zip of
   their work there (`kerf-<id>.zip`); their rows are left alone, never deleted, until the owner decides. Delete `ums-map.csv` and
   the pairs file afterwards.

If someone signed in with UMS before the school was linked, Kerf made a new, empty school for the group. `--link` removes that
empty school and takes the group over (it refuses if that school has any classes, files, lasers or staff). People signed in to it
are signed out and land in the right school when they sign in again.

## Classes come from UMS (shared 0.2.50)

In a school linked to UMS, Kerf keeps no class list or roster of its own (`server/kerf_server/services_umsclasses.py`):

- **Teachers** see the UMS classes they teach (`GET /v1/me/classes`, asked with their own context token). A school admin also sees every
  UMS class Kerf has met in the school. A class's pupils come from `GET /v1/classes/{id}/members` each time (cached a minute per sign-in).
  UMS sends names and emails there: emails are dropped in `ums.py`; names go to staff screens for that answer only, never stored or logged.
- **Pupils**' classes are the `pupil` class ids in their context token (kept on their `ums_sessions` row as ids).
- **What Kerf still owns** per class is a `classes` row with `source = "ums"` and `source_id` = the UMS class id: its Kerf code (which
  activities point at), approval, laser group and archived. The row is made the first time Kerf sees the class; its label follows the UMS
  name. A class Kerf has not seen yet counts as "needs approval".
- **Making things**: teachers add pupils from Kerf as UMS PIN pupils (`POST /v1/classes/{id}/pupils`, a name each) and print cards with
  the PIN; new PINs use `POST /v1/persons/{id}/pin`. UMS has no endpoint yet for a teacher to make a class, rename it, or remove a pupil
  from it, so those are done in DINO (or with the UMS admin tools) for now, and Kerf says so.
- **Pupil cards from UMS** carry the UMS school code, the pupil ID and a PIN (no group code). On the sign-in page the pupil picks
  *Sign in with Pupil Card*, then *My card has no group code*, which starts `/auth/ums/start?pupil=pin` (Keycloak's pupil card form).
- Import from DINO and Sync with DINO are gone.

### Linking the old groups: `kerf-admin ums-classes`

Kerf's groups from before the link keep their activities, hand-ins and feedback. Link each to its UMS class so those stay with the class.
Run it after `ums-migrate --link` (people first, so the pupils' work is already under their UMS ids).

1. On the UMS server, export the group's classes (ids, codes and class names only, no people):

   ```sh
   cd /opt/dino-ums/deploy
   docker compose exec -T postgres psql -q -U postgres -d ums -v ON_ERROR_STOP=1 > ~/ums-classes.csv <<'SQL'
   copy (select c.id::text as class_id, c.code, c.name, c.group_id::text as group_id
           from class c where c.group_id = '<group id>' and c.status = 'active') to stdout with csv header;
   SQL
   ```

2. Copy it to the Kerf server and dry-run:

   ```sh
   docker compose -f docker-compose.cloudflare.yml exec -T kerf kerf-admin ums-classes --school <school> --map - < ums-classes.csv
   ```

   It matches a group imported from DINO by its DINO class id (UMS kept DINO's group ids as class codes), then a group whose code is a UMS
   class code, then one whose note is exactly one UMS class's code or name. It lists what it would link, how many activities each keeps,
   and anything not matched or in conflict. Link the rest by hand with `--pair <kerf code>=<UMS class id>` (repeatable).

3. Run the same with `--apply`. Each linked group keeps its code, activities, approval and laser settings; its old member list goes (UMS
   has the roster), waiting join requests are declined, and an `audit_events` row (`ums_class_linked`) records what it was. Running it
   again only does what is left. A group nobody links stays one of Kerf's own groups, as before.

## Removing DINO sign-in (after UMS is tested)

Set `KERF_DINO_SIGNIN=false`, check, then delete `sso.py`'s DINO parts, the `dino` sign-in method and its Editor code (`sso.ts`) in a
later change.

## The move to one sign-in, in order (owner's decisions, 2026-12-05)

Everyone signs in through UMS; Kerf has no sign-up or accounts of its own (shared 0.2.55). Kerf keeps no copies of identity or
roster data: it keys its own work on UMS ids and reads the rest from UMS when it needs it. Per school, dry run first, ids and counts
only, a backup of `/data/kerf.db` before every `--apply`, and the owner sees the counts before anything is applied or dropped:

1. **Schools.** Every Kerf school maps to one verified UMS school group (made or verified in UMS by the owner), then
   `kerf-admin ums-migrate --map ... --link <school>=<group id>`. A Kerf school with no UMS school, after its admin has been told:
   `GET /exports/school`, then `kerf-admin delete-school --school <school>` (dry run, then `--apply`) once the owner agrees.
2. **People.** `ums-migrate --map ...` (DINO ids already match; staff by email hash), then `--pairs pairs.csv` for group-code pupils,
   then `--apply --export-unmatched /data/unmatched` (see above). Unmatched work is exported, never deleted, until the owner decides.
3. **Classes.** `kerf-admin ums-classes --school <school> --map ... [--pair CODE=CLASS_ID] --apply` links each Kerf group to its UMS
   class. A group with no UMS class: the school makes it in UMS, then link it.
4. **Drop the copies.** `kerf-admin drop-copies` prints what it would delete (staff accounts, emailed links, pending registrations,
   non-UMS identities, group-code pupils, memberships, join requests, DINO display names, people's Kerf tokens, school codes and
   sign-in settings, UMS classes' join codes and teachers). `--apply` refuses while any school is unlinked, and writes one
   `copies_dropped` audit event (counts only). Files, hand-ins, feedback, activities, lasers and materials stay.
5. **DINO off.** Once UMS sign-in has been tested live: unset `KERF_DINO_SIGNIN`, then remove `sso.py`/`sso.ts` in a later release.

Plans: a UMS school's plan comes from `GET /v1/groups/{grp}/entitlements?app=kerf-sabre`: its tier and the `features` that name
Kerf's features (`laser`, `activities`) and limits are held in memory only (`services_terms.UMS_PLANS`). When Kerf has not seen it since
a restart, it reads it through the latest signed-in person's UMS context (`services_ums.plan_fetcher`); until then the school keeps
everything, so lasers never stop. School and class names are likewise held in memory only (`ums_live`), filled at sign-in and from
class lists. Since shared 0.2.56 Kerf has no columns for them: start-up drops `schools.name|plan|code|sign_in|terms` and
`classes.label|join_code|teacher_id`, and a production server refuses to start until every school is linked and the copies are
dropped (steps 1 to 4 above). Deploy 0.2.56 only after the move.

