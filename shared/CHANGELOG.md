# shared/ changelog

Schemas and the API contract are versioned together. Breaking change = major bump + migration note.

## 0.2.58 - a cut carries on when the connection drops (additive)
- The Cutter no longer holds and resets the laser when its connection to the Server drops during a cut (owner's decision, 2026-12-17). It already downloads the whole G-code file before starting, so it finishes the job from its own copy and keeps reconnecting. Faults on the laser itself still stop it at once. The Cutter setting `stop_on_server_loss_s` (> 0) brings back hold-and-reset after that many seconds offline; the old `ws_loss_grace_s` is ignored.
- `CutterJobResult` is kept on the Cutter's disk and sent again on every reconnect until the Server answers the new `ServerResultAck` (`{"type": "result_ack", "jobId"}`). The Server answers it for every result, also one it ignores because the job was already finished.
- `CutterHello.jobId`: the job the Cutter is still cutting. The Server picks it up again (`currentJobId`) when it had lost track of it, for example after a Server restart.
- The Cutter tries the G-code download again (up to 3 times, within 12 s) when the server cannot be reached, answers 429/5xx, or the download is cut off.
- The Station page says when a laser is cutting while its connection is down, and that the laser's own stop button is the way to stop it then.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.58`.

## 0.2.57 - the settings a file cuts with (additive)
- `GET /presets/{presetId}?version=N` (anyone who can read presets, stations too) returns that version of the material: the one a file was sent with (`job.preset.version`), which is what its G-code uses even after the material is edited. Without `version` it is the latest, as before. `404` if there is no such version.
- The Station page shows the selected file's Cut and Score power, speed, passes and air for that laser (its overrides applied), and says when the material has been edited since the file was sent, with a button to use the new settings (`PUT /jobs/{jobId}/preset` with the same material).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.57`.

## 0.2.56 - no copies: school names, plans and class names are read live from UMS (breaking; deploy only after the move to UMS)
- Kerf keeps no copy of a school's name, plan, school code, sign-in settings or terms, nor of a class's name, note, join code or teacher. On start-up the server drops those columns (`schools.name, plan, code, sign_in, terms`; `classes.label, join_code, teacher_id`). Outside development servers it refuses to start while a school is not linked to UMS or Kerf's own `staff_accounts`/`pupils` still have rows: run `ums-migrate`, `ums-classes` and `drop-copies` first (docs/AUTH-UMS.md).
- Names and plans are read from UMS at sign-in and held in memory only: `name` in `GET /school` and `GET /schools` (and `schoolName` in `/auth/me`) is null until someone of the school has signed in since a restart; the plan is fetched through a signed-in person's UMS context when unknown, and a school whose plan is unknown keeps everything (lasers never stop).
- Removed: `PATCH /schools/{id}` (plan, rename), `GET|PUT /platform/terms`, `GET|PUT /schools/{id}/terms`, the `Terms` and `SchoolTerms` schemas, `name` in `PATCH /school` (422; `autoApprove` only), `code` in school documents, `schoolCode` in `/auth/me` (null). `GET /school/terms` is `{features, limits, paid}` (no grants). `POST /schools` is `{id, umsGroupId?}`.
- Classes: `label` is the UMS class name (null for Kerf's own groups); `joinCode` of a Kerf group is its code; `teacherId`/`teacherName` are null and every teacher of the school manages its Kerf groups. `PUT /classes/{code}` with `label` or `joinCode` answers `409 ums_class` (UMS class) or `422`.
- The Admin site has no school rename, plan select or terms pages, and no class note or join-code editing.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.56`.

## 0.2.55 - one sign-in: the school account (breaking for Kerf's own accounts)
- Everyone signs in through the school account service (dino-ums): the sign-in page, the Editor and the Admin site have one "Sign in" button. Card or account is chosen on the school account's own page. Sign-up is the school account's: Kerf has no sign-up, password or account pages, buttons or links.
- Removed: `POST /auth/staff/login`, `/auth/password/forgot`, `/auth/password/change`, `/auth/email/start`, `/auth/email/finish`, `/auth/register`, `/auth/register/finish`, `/auth/pupil` (Pupil Cards), `GET /staff/people`, `POST /staff/invite`, `DELETE /staff/people/{personId}`, `GET|PATCH /school/sign-in`, `POST /groups/join`, `GET /me/join-requests`; `adminEmail` on `POST /schools`; `email`, `password` and `registration` in `GET /auth/config`. `/register` redirects to `/sign-in`. Old emailed links are ignored.
- Kerf's own groups take no join requests (`GET /classes/{code}/join-requests` is `[]`, deciding is `404`), and outside development servers (`KERF_AUTH_MODE=pins`) they make no classes, pupils, passwords or cards: `409 use_school_account`. UMS classes are unchanged.
- A UMS school's Kerf appears when its staff first sign in (no `KERF_REGISTRATION` switch). `KERF_REGISTRATION`, `RESEND_API`, `KERF_EMAIL_FROM` and `KERF_ADMIN_EMAIL` are no longer read.
- A UMS school's plan `features` (laser, activities, limits) from `entitlements?app=kerf-sabre` are honoured, held in memory only. `kerf-admin drop-copies` deletes Kerf's copies of people and memberships once every school is in UMS (dry run unless `--apply`).
- `kerf-admin ums-migrate` gains `--pair KERF_ID=PERSON_ID`, `--pairs file.csv` and `--export-unmatched DIR` (docs/AUTH-UMS.md).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.55`.

## 0.2.54 - exports of Kerf's own work; deletion commands (additive)
- `GET /exports/me` (anyone signed in: their files, hand-ins and feedback), `GET /exports/classes` (teacher: the classes they teach, with activities, hand-ins, feedback and the files made for them), `GET /exports/school` (school admin: everything Kerf holds for the school, including lasers and materials). Each is a zip of JSON (and G-code) keyed on UMS ids: no names, emails, PINs, passwords or sign-in data. Each export is an `audit_events` row (`action: export`, counts only). They work while the school is read-only.
- `kerf-admin delete-person <person_id>` and `kerf-admin delete-school <group_id>`: dry run (counts) unless `--apply`; run when UMS has deleted the person or the school group (UMS sends no webhooks yet).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.54`.

## 0.2.53 - teacher tools through UMS
- In a school linked to UMS, `POST /classes {label, requireApproval?}` makes the class in UMS (`POST /v1/classes`, as the teacher, in their UMS school) and links it (was `409 ums_school`). `ClassInfo` of a UMS class carries the teacher's UMS `joinCode` and new `joinLink` (from `GET /v1/me/classes`), and `joinRequests: null`.
- `GET /classes/{code}/join-requests` for a UMS class lists the pupils waiting in UMS (`id` = `pupilId` = person_id, `displayName` read for that answer only); `POST .../join-requests/{id}/approve|decline` decides in UMS. Request ids are now strings in the path (Kerf's own still numbers).
- `POST /pupils/{pupilId}/reset-password` (teacher): a temporary password for a UMS pupil who signs in with a password (`{pupilId, temporaryPassword}`, shown once, never stored or logged); `409 no_password` for a PIN pupil.
- All of these are refused while the school has no data agreement (`403 school_agreement_required`) or it has ended (`403 school_read_only`). Renaming a class and removing a pupil are still done by the school admin in UMS.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.53`.

## 0.2.52 - read-only schools, schools without an agreement, classes Kerf doesn't cover
- Every write (`POST`/`PUT`/`PATCH`/`DELETE`) for a school whose UMS data agreement has ended (`dataState: read_only`) answers `403 school_read_only`, except signing in and out (`/auth/*`), the open tabs (`PUT /workspace`), `POST /dxf/cleanup` (stores nothing) and exports. Reading and downloading still work. The state comes from the person's own UMS sign-in, or for other sign-ins of the school (a Cutter's station token) from the school's latest UMS sign-in.
- While a school has not signed its agreement (`dataState: none`) pupil features answer `403 school_agreement_required`: adding pupils, new PINs/passwords for cards, join requests, activities.
- Classes the school has not added to Kerf in UMS (`licensed: false` on `GET /v1/me/classes`; true or null = covered) are left out of `GET /classes` and of a pupil's classes, no Kerf row is made for them, and new activities, hand-ins and files for them answer `403 class_not_covered`. Their old work stays readable for their teachers.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.52`.

## 0.2.51 - UMS refusals say why; sign-in notices; the school's data agreement (additive)
- A UMS refusal at sign-in or renewal gets its own message: `app_not_enabled`, `school_agreement_required`, `school_data_expired`, `no_school`, `signup_required`, `app_access_pending`, `app_access_revoked`, `account_not_active`. At renewal the answer is `401` with that `code` (the Editor keeps the server's words).
- `POST /auth/ums/redeem` adds `dataState` and `notices: [{id, text}]` (shown once by the sign-in page, held in memory only); new `POST /auth/ums/notices/seen {ids}`.
- `GET /auth/me` adds `dataState`: `active` | `none` | `read_only` from the context token's `data` claim (missing/unknown/`pilot` = `active`).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.51`.

## 0.2.50 - classes come from UMS; Import from DINO removed
- In a school linked to UMS (`School.ums_group_id`), `GET /classes` lists the UMS classes the person teaches (a school admin: also every UMS class Kerf has seen in the school), as `ClassInfo` with `source: "ums"`, the UMS class name as `label`, `pupilCount: null`, `joinCode: null`, `teacherId: null`; Kerf's own groups from before the link are still listed until they are linked. A Kerf code is made for each UMS class the first time it is seen; activities point at it. `GET /classes/{code}/pupils` reads the roster from UMS (`pupilId` = UMS person_id, `pupilCode`, `displayName` read for that answer and never stored). `POST /classes` is `409 ums_school`; a UMS class's name, join code, pupils' names and removing pupils are `409 ums_class`; approval, archiving and laser group still change. Adding pupils makes PIN pupils in UMS (names required, `422 names_needed`; `created[].pupilCode`, `schoolCode`). `POST /classes/{code}/passwords` and `POST /pupils/{id}/reset-pin` give new UMS PINs. UMS unreachable is `503 ums_unavailable`; a teacher not signed in with UMS gets `409 ums_needed`.
- A pupil's classes are the `pupil` classes in their UMS context token: activities, approval (a class Kerf has not seen yet needs approval) and laser groups follow them. `GET /groups` gives UMS classes with UMS person_ids.
- `GET /auth/ums/start?pupil=pin`: Keycloak shows its pupil card form (school code, pupil ID, PIN).
- **Removed:** `GET /dino/classes`, `POST /dino/classes/import`, `POST /classes/{code}/dino-sync`. Groups imported before stay (`source: "dino"`, read-only for pupils and names) until `kerf-admin ums-classes` links them to their UMS classes. This removes API endpoints only (no document schema changes), and their only client was the Editor shipped with this server, so it stays a 0.2.x bump: older documents keep saving.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.50`.

## 0.2.49 - sign in with the school identity service (UMS) (additive)
- `GET /auth/ums/start?app=editor|admin`, `GET /auth/ums/callback` (Keycloak's redirect URI), `POST /auth/ums/pick` (group picker form) and `POST /auth/ums/redeem {ticket}` -> `{token, role, id, app, expiresAt}`. OIDC code + PKCE against Keycloak is done by the server with its client secret; the Keycloak refresh token and the UMS context token never reach the browser. The browser gets a Kerf session token starting `ku_`, which the server renews behind the scenes (context tokens last 15 minutes).
- `AuthConfig.ums` (`{startUrl}` or null). `GET /auth/me` `method` may be `ums`. `POST /auth/logout` with a `ku_` token also ends the Keycloak session.
- A UMS sign-in's `id` is the UMS person_id (the context token's `sub`); for people who came from DINO it is the same as their DINO user ID.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.49`.

## 0.2.48 - staff fix a waiting file's shapes at the laser (additive)
- `PUT /jobs/{jobId}/objects {objects}` (teacher, admin, technician; paid feature): replaces the shapes of a file that is waiting (`submitted` or `approved`), e.g. with duplicate lines taken out on the Station page. The file keeps its ticket and place; the whole job is validated against `job.schema.json` and checked for cutting again (open Cut paths stay a warning: the file was already accepted), the estimate and warnings are recomputed and any frame is cleared. Nothing changes on a `422`. `409` for a file that is not waiting. Event `design_changed` `{before, after}` (shape counts).
- `PUT /jobs/{jobId}/preset` now also treats open Cut paths as a warning (they were accepted when the file was sent), so a file with open paths can be given another material.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.48`.

## 0.2.47 - staff sign in with email and password; email checks the address (additive)
- `POST /auth/staff/login {email, password, school?}`: staff sign in with their school email and a password. Wrong email or password is one `401 bad_login`; 5 wrong in a row lock the account for 15 minutes (`429 locked`); `429 too_many_attempts` per computer; `403 sign_in_off` when the school has its `email` method off (stored name unchanged; shown as "Email and password"); `409 choose_school` with `details: [{school, name}]` when the same email and password are good at several schools (send again with `school`). The session is a `Token.method` `password`, accepted alongside DINO like `email` and `group`.
- `POST /auth/password/forgot {email, app?}`: emails a one-time link to set a new password (30 minutes), with the same answer and limits as sign-in links had. `POST /auth/email/start` is now the same request (deprecated); nobody signs in by link alone any more.
- Invite (7 days), registration (24 hours) and reset links open Choose a password: `POST /auth/email/finish {token, password}` and `POST /auth/register/finish {token, password}`. Without a password (an old page) they answer `422 password_needed` and the link is not used up; a weak password is `422 weak_password` (see `PasswordRules`). Setting a password ends the account's other sessions, uses up its other links and clears any lockout, then signs the person in.
- `POST /auth/password/change {current, new}` (password sessions): `403 wrong_password`, `409 no_password`, `422 weak_password`; other sessions end, this one stays.
- `GET /auth/me` carries `method` (`dino`, `password`, `email`, `group` or null). `StaffPerson.hasPassword`. `AuthConfig.password`. New schemas `StaffSession`, `PasswordRules` (scrypt n=2^15, r=8, p=1, 16-byte salt, stored as `scrypt$n$r$p$salt$hash`).
- Staff who signed in by link before have no password: they use Forgot your password? once.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.47`.

## 0.2.46 - station names unique within a school (additive)
- `PUT /machines/{machineId}` answers `409 name_in_use` when another station in the same school already has that name (compared without regard to capitals or extra spaces). Stations saved before keep their names; the rule applies when a station is next saved.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.46`.

## 0.2.45 - school admins rename their school (additive)
- `PATCH /school` also takes `name` (school admins only; a teacher sending it gets `403 forbidden` and may still send `autoApprove`). The name is trimmed, 1 to 128 characters, no control characters (`422 invalid` otherwise); the school ID and school code stay the same. `PATCH /schools/{id} {name}` (site admins) now follows the same rules: a name over 128 characters or with control characters is refused instead of cut short.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.45`.

## 0.2.44 - pupils' names from DINO classes (additive)
- When DINO's class list gives a pupil as `{id, name}` (it gives plain IDs today), Kerf keeps the name as the pupil's staff-only display name on Import from DINO and on every Sync with DINO (even one that only shows the changes). `GET /groups` still returns IDs only. Names are never logged and never shown to pupils.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.44`.

## 0.2.43 - DINO groups use the DINO class id, have no join code; teachers by name (additive)
- A group imported from DINO gets the DINO class id as its code (e.g. `26-8D-DT`) when no other group on Kerf uses it; groups imported before get it at server start-up (members, activities and join requests move with it). It has **no join code** (`ClassInfo.joinCode: null`): Pupil Card sign-in and join requests do not find it, and `PUT /classes/{code} {joinCode}` answers `409 dino_group`. Keep it up to date with `POST /classes/{code}/dino-sync`.
- Only Sync with DINO changes a DINO group's pupils: adding or removing pupils, their names, new passwords and editing the group's note or join code answer `409 dino_group`. Archiving it, and Kerf's own settings (approval, laser group), still work.
- `ClassInfo.teacherName`: the teacher's name when Kerf has one. `GET /auth/me` carries `name` for staff (their own; never for pupils).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.43`.

## 0.2.42 - import DINO classes as groups, and re-sync them (additive)
- `GET /dino/classes`, `POST /dino/classes/import {ids}`, `POST /classes/{code}/dino-sync {apply}` (teachers signed in with DINO; anything else is `409 dino_needed`). An imported group is named after the DINO class, owned by the teacher, has `source: dino`, and holds the pupils' DINO IDs. Re-sync shows who would be added and removed before changing anything; removing takes a pupil out of that group only (account and files kept).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.42`.

## 0.2.41 - pupils ask to join a group; a teacher approves (additive)
- `POST /groups/join {groupCode}` (pupils, however they signed in): finds the group by its **join code** in the pupil's own school (not archived; `404` otherwise) and makes a waiting request (`201`); a request already waiting is returned (`200`). `409 already_member`, `409 too_many_requests` (10 waiting). `GET /me/join-requests`: the pupil's own requests with `groupCode`, `groupLabel` and `status` (`pending`, `approved`, `declined`).
- Teachers who manage the group (admins: every group of the school; anyone else `404`): `GET /classes/{code}/join-requests` (waiting pupils, with `displayName` when Kerf has one), `POST /classes/{code}/join-requests/{id}/approve` (adds the pupil to the group, making their account if Kerf has none, bringing back an archived pupil; `409 limit_reached` when the group is full on a free plan) and `.../decline`. Who decided and when is kept.
- `ClassInfo.joinRequests`: the number waiting, for a badge.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.41`.

## 0.2.40 - free schools register themselves (additive)
- `POST /auth/register {schoolName, name, email}` (anyone): stores a pending registration (only the SHA-256 of the link) and emails a confirmation link, `/sign-in?register=<token>`, that works once for 24 hours. Nothing is made until it is used. The same answer whatever happens; limited per address (3 per 15 minutes, quietly) and per computer (10 per day, `429`). `403 registration_closed` when the server has self-registration off (`KERF_REGISTRATION=false`).
- `POST /auth/register/finish {token}`: makes the school on the **free** plan (ID from the name: lower case, dashes, at most 32 characters, `-2`, `-3`... on a clash; a school code; a copy of the default terms; group code and email sign-in on) and the person its first **admin** (an email account with their name), and returns a session like `/auth/email/finish` plus `school`, `schoolName`, `schoolCode`. `401 link_invalid` for a used, expired or unknown link.
- `GET /auth/config` carries `registration` (and documents `email`). Paid schools are still approved by the site admin.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.40`.

## 0.2.39 - Pupil Card sign-in (additive)
- `POST /auth/pupil {schoolCode, groupCode, pupilId, password}`: pupils sign in with their Pupil Card, on any server, when their school has Group code sign-in on (`403 sign_in_off` otherwise). The group code is the group's join code. Wrong anything is one `401 bad_login`; per-pupil lockout and per-computer throttle as before. The session is a normal pupil token for that school.
- New pupils get a **two-word password** (e.g. `tiger-river`) instead of a 5-digit PIN; `created[].password` (and `pin`, the same, for older clients). Case, spaces, dots and underscores between the words do not matter when signing in.
- `POST /classes/{code}/pupils` also takes `pupils: [{id?, name?}]` (no id: Kerf makes a 5-digit one; `name` is a display name) and `generate: N`. `POST /classes/{code}/passwords {pupilIds?}`: new passwords for a group (old ones stop working), for printing Pupil Cards. `PUT /classes/{code}/pupils/{pupilId} {displayName}`. `POST /pupils/{id}/reset-pin` also returns `password`.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.39`.

## 0.2.38 - staff email sign-in links and invites (additive)
- `POST /auth/email/start {email, app}`: a one-time sign-in link (15 minutes) is emailed to each school where the address has a staff account and the school's `email` sign-in is on. Same answer for unknown addresses; limited per address and per computer. `POST /auth/email/finish {token}` trades the link's token for a session token (works once). Links open `/admin/?signin=<token>` or `/?signin=<token>`.
- School admins: `GET /staff/people`, `POST /staff/invite {email, role, name?}` (a 7-day invite link), `DELETE /staff/people/{personId}`. Site admins: `POST /schools` takes `adminEmail` (and `adminName`) to invite the school's first admin; the answer carries `adminInvite`.
- `GET /auth/config` carries `email: true`. Emails come from `kerf-no-reply@mr-salih.org` (Resend).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.38`.

## 0.2.37 - pupils' groups on queue entries and file lists (additive)
- For staff (never pupils), `GET /queue` entries carry `pupilGroups` (`[{code, label}]`, the pupil's groups in the school, archived groups left out) and the file's `name`; `GET /jobs` items carry `pupilGroups`. The Admin queue, waiting files, processed files and the Station queue use them to filter by pupil name and group.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.37`.

## 0.2.36 - archived pupils; permanent delete only by a school admin (additive)
- Removing a pupil from their last group **archives** them (it used to delete them): signed out, cannot sign in (a DINO pupil gets `403 archived`), files, work and display name kept. `GET /pupils/archived` lists them; adding one to a group brings them back (`restored` in the answer, same PIN).
- `DELETE /pupils/{pupilId}` (school admins only): deletes an archived pupil for good with their files, G-code, history, activity work, feedback, open tabs, display name and sign-in links. `409 not_archived` for a pupil still in a group, `409 in_use` while a file is on a laser. Every permanent delete is recorded (who, which pupil, how many files; IDs only).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.36`.

## 0.2.35 - terms: configurable free tier, copied to each school (additive)
- A free school's plan is its **terms**: `features` (`laser`: the queue, approval, sending, Station pages, the camera; `activities`: activities and feedback), `limits` (`groupsPerSchool`, `pupilsPerGroup`, `filesPerPupil`, `laserGroups`; null = no limit) and **grants**, extras for a time (e.g. "3 months of everything", "the laser for 10 groups for 12 months"). A paid school has everything with no limits.
- Site admin: `GET/PUT /platform/terms` (Kerf's default; grants in `months`), `GET/PUT /schools/{schoolId}/terms` (one school; grants with `from`/`until`). A new free school gets a **copy** of the default at registration; changing the default later never changes it. Staff: `GET /school/terms`. `GET /auth/me` carries `features` and `limits`.
- The `403 paid_feature` gates now follow the school's features (activities routes follow `activities`, everything else `laser`). While `laserGroups` is limited, a school admin picks the laser groups (`ClassInfo.laser`, `PUT /classes/{code} {laser}`; 409 `limit_reached` past the limit, 403 for a teacher) and a pupil outside them gets `403 not_laser_group` on submit.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.35`.

## 0.2.34 - groups: several per pupil, join codes, archiving, free limits (additive)
- A pupil can be in **several groups** of their school. `POST /classes/{code}/pupils` adds a pupil who is already in another group of the same school (`added`, no new PIN); `conflicts` now means an ID taken in another school. Removing a pupil takes them out of that group only; out of their last group they are removed as before. Pupils sign in through any of their groups and see the activities of all of them. `ClassPupil.groups` lists them.
- Groups have a **join code** (`ClassInfo.joinCode`, unique in the school, defaults to the code, editable with `PUT /classes/{code} {joinCode}`), can be **archived** (`archived`; hidden from `GET /classes` unless `?archived=true`, cannot be signed in through) and renamed. `POST /classes` without `code` makes one. `ClassInfo.source` says where a group came from.
- A free school's limits answer **409 `limit_reached`** (details `[{limit, max, current}]`): 20 groups (archived groups do not count), 50 pupils per group (nothing is added past it), 20 files per pupil.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.34`.

## 0.2.33 - per-school sign-in methods and linked identities (additive)
- `GET /school/sign-in` (teacher, admin) and `PATCH /school/sign-in` (admin): `{methods: {dino, google, microsoft, groupCode, email}, googleDomain, microsoftTenant, canEnable, available}`. A new school starts with `groupCode` and `email` on and the rest off; a school from before this (the DINO school) has DINO on. `409 not_set_up` turning on Google or Microsoft before Kerf is registered with them, or DINO for a school it is not linked to (`KERF_SSO_SCHOOL`); `409 would_lock_out` turning off every staff method. `available` says which sign-in screens exist yet (DINO today; the others can be set ahead).
- A DINO sign-in to a school that has switched DINO off answers `403 sign_in_off` (site admins are never locked out).
- Sign-ins are linked to the person as identities (provider + subject -> Kerf ID); a DINO account's Kerf ID stays its DINO ID.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.33`.

## 0.2.32 - free and paid schools, school codes, site admins (additive)
- Schools have a **plan** (`free` or `paid`; a school made before plans existed counts as paid) and a short **school code** (5 characters from an alphabet without look-alike characters, unique across Kerf). `GET /school` and the school list carry `code` and `plan`.
- The **paid service** answers `403 paid_feature` for a free school: the queue and approval, sending for cutting (`POST /jobs` with `status: submitted`, `POST /jobs/{id}/submit`), Station pages and lasers (`/stations`, frame, placement, start, take), the Cutter download, the camera, and activities and feedback. The Cutter WebSocket closes with **4402** for a free school (the Cutter does not reconnect). The free tools are unchanged: the Editor, saving files, materials, classes and pupils.
- **Site admins** (the Platform): `GET /schools`, `POST /schools` (new schools default to `free`; `plan` may be given), new `PATCH /schools/{schoolId} {plan?, name?}`. A site admin is a DINO account listed in the server setting `KERF_SITE_ADMINS`, or a stored platform token. `GET /auth/me` carries `siteAdmin`, and the school's `plan`, `schoolName` and `schoolCode`.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.32`.

## 0.2.31 - naming only
- `openapi.yaml`: the API title is "Kerf API" (it was named after a school). The product and its parts are Kerf Editor, Kerf Server and Kerf Cutter; the owner is mr-salih.org. No endpoint, field or behaviour changes.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.31`.

## 0.2.30 - the teacher's DINO classes with their pupils (additive)
- `openapi.yaml`: `GET /groups` (teacher, admin): `[{id, name, subject, yearGroup, pupils: [pupil ID]}]`. With DINO sign-in it is the signed-in teacher's classes from DINO (`GET /oauth/groups`, scope `groups`, called with the teacher's own token); otherwise Kerf's own classes. IDs only. Sign-in now asks DINO for `profile groups` (`KERF_SSO_SCOPES`). The Editor's "Import pupils' files" lists these classes.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.30`.

## 0.2.29 - send with open Cut paths once the pupil has confirmed (additive)
- `openapi.yaml`: `POST /jobs/{jobId}/submit` takes an optional body `{acceptOpenPaths: true}`. A server set to block open Cut paths (`KERF_OPEN_CUT_PATHS=block`, the default) still answers `422 open_cut_path` without it, now saying the sender can confirm; with it the file is accepted with the warning "N open path(s) on the Cut layer will be cut as drawn". The Editor warns the pupil, marks the open ends and sends the flag only after they approve. Every other check (bed, preset, G-code) still applies.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.29`.

## 0.2.28 - delete materials, change a file's material, put processed files back (additive)
- `openapi.yaml`: `DELETE /presets/{presetId}` (teacher, admin): takes a material out of the catalogue. `409 material_in_use` while files waiting for approval, in the queue or on a laser use it. Every version is kept (marked deleted), so files already cut can still be opened; `GET /presets` and new files no longer see it, and sending a draft in a deleted material answers `422 unknown_preset`. Creating a material with a deleted material's id brings that id back as its next version.
- `PUT /jobs/{jobId}/preset {presetId}` (teacher, admin, technician): change the material of a file that is waiting for approval or in the queue. It keeps its place; its estimate and warnings are worked out again and an old frame is cleared. Event `material_changed`.
- `POST /jobs/{jobId}/requeue` (teacher, admin): a processed file (`done`, `failed`, `cancelled`, including rejected) goes back to the end of the queue, approved, with a new ticket. Event `requeued`.
- `GET /jobs` takes `limit` (1 to 1000).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.28`.

## 0.2.27 - mark a material tested on a laser (additive)
- `openapi.yaml`: `POST /presets/{presetId}/tested {station, tested?}` (teacher, admin, technician) adds the laser to (or, with `tested: false`, removes it from) the preset's `testedOn`, as a new preset version.
- Behaviour: a material that has not been test-gridded on a laser **no longer blocks Start** (`422 untested_material` is gone); it stays a warning. `allowUntested` is accepted and ignored.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.27`.

## 0.2.26 - auto-approve switch (additive)
- `openapi.yaml`: `GET /school` carries `autoApprove`; new `PATCH /school {autoApprove}` (teacher or admin). While it is on, every file submitted in that school is approved at once and goes straight to the queue, whatever its class's approval setting. Files already waiting when it is switched on are not approved by it. A school that has never set it uses the Server's `KERF_AUTO_APPROVE` (default **on**).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.26`.

## 0.2.25 - file names, delete, and open tabs that follow the person (additive)
- `job.schema.json`: optional `name` (the pupil's title for a file, at most 60 characters). The Server stores and returns it.
- `openapi.yaml`: `PUT /jobs/{jobId}/name` renames a file in any state (owner only); `DELETE /jobs/{jobId}` deletes a draft, cancelled, rejected or failed file (owner only; `409 in_queue` while it is waiting or on a laser, `409 keep_record` for a finished cut, `409 handed_in` for work handed in for an activity; its G-code and history go with it).
- `openapi.yaml`: `GET /workspace` and `PUT /workspace`: the files a person has open in the Editor (tab order, tab names, the one showing), kept per person on the server so another browser shows the same tabs after signing in. Only the caller's own, still existing files are kept or returned; at most 30.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.25`.

## 0.2.24 - another laser takes over a file (additive)
- `openapi.yaml`: `POST /jobs/{jobId}/take` (teacher, admin, technician; body `{station}`): a waiting (`approved`) file that was assigned to, or being framed on, another laser becomes this laser's. It keeps its place in the queue; a frame made on the other laser is forgotten, so it must be framed again here. `409 not_approved` for a file that is not waiting. Event `taken_over` records from/to.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.24`.

## 0.2.23 - disconnect a Cutter from the Station page (additive)
- `openapi.yaml`: `POST /stations/{stationId}/disconnect` (teacher, admin, technician): closes the Cutter's WebSocket with code **4001**; the Cutter stays disconnected until someone starts it again. `409 station_offline` when none is connected, `409 station_busy` while it is cutting or not idle.
- WebSocket close codes the Cutter must **not** reconnect after: `4000` (another Cutter connected as this laser and replaced it), `4001` (disconnected by staff), `4401` (token refused), `4403` (new: a Cutter that says it is a different laser than its token's; each station token is for one laser). Any other drop still reconnects.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.23`.

## 0.2.22 - Cutter kinds named by laser (rename)
- `openapi.yaml`: the Cutter download `kind` value `real` is now **`creality-falcon`** (the Creality Falcon Cutter, which drives Falcon lasers over GRBL). `practice` is unchanged. `GET /cutter/kinds` is keyed by the new value, `POST /cutter/package` takes and returns it, and the download is `kerf-cutter-creality-falcon.zip` (the build still makes `cutter/build/kerf-cutter.zip`). A later Cutter for another laser type (the GCC Mercury III) gets its own value.
- **Migration:** only the Admin site used `kind`; it moves to the new value in the same change. Any other caller sending `kind: "real"` now gets `422 invalid`.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.22`.

## 0.2.21 - staff see pupils' names (additive)
- **Privacy rule change (decided by the school):** Kerf now keeps a display *name* for a signed-in person, taken from DINO's `userinfo` (`name`, `profile` scope) when they sign in. Never an email. It is shown to **staff of the same school only** (teacher, admin, technician), never to other pupils, never in logs, and deleted when the pupil is removed from a class. Everything else still uses IDs.
- `openapi.yaml`: new `POST /auth/profile` (any DINO sign-in; the server asks DINO itself with the caller's token and stores the name; `{name}` or `{name: null}`, never an error if DINO cannot be reached). Optional `pupilName` on `QueueEntry` and on job lists for staff, `displayName` on class pupils and the progress grid.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.21`.

## 0.2.20 - a technician rejects a queued file with a note (additive)
- `openapi.yaml`: `POST /jobs/{jobId}/reject` also accepts a technician, for a file that is `approved` (waiting in the queue); `409` for one still waiting for approval. The job's `statusReason` is `Rejected at the laser: <note>`. Taking a file ahead of the queue is the existing `skipQueue` flag, which a technician may now use.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.20`.

## 0.2.19 - DINO is the only way in; technician role (additive)
- `openapi.yaml`: new role `technician` (from a DINO token's `roles`; admin > teacher > technician > pupil). A technician runs the laser stations and nothing else: the station endpoints (queue, frame, placement, start, pause/resume/stop, camera, camera calibration and calibration marks, `skipQueue`) accept it, every teacher/admin endpoint refuses it. `Me.role` and the role lists include it.
- A running server is **DINO-only** (`KERF_AUTH_MODE=planner`, now the default; it needs `KERF_SSO_ISSUER`). Stored tokens for pupils, teachers and admins stop working (401), `POST /auth/login` (class code + PIN) answers `404 sso_only`, `POST /staff` and `kerf-admin create-token` only make `station` tokens, `POST /schools` takes no `adminId`. The Cutter's station token and the platform owner's token are the only stored tokens left. `pins` and `both` remain as test and local-development modes.
- Editor and Admin: no class code + PIN form, no pasted-token sign-in, no PINs. A technician sees only a "Station pages" page on the Admin site; an admin also has it. `/?station=<laser>` opens that laser's Station page.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.19`.

## 0.2.18 - sign in with planner-004 (additive)
- `openapi.yaml`: bearer tokens may also be a planner-004 (DINO) JWT for pupils, teachers and admins (never stations or the platform). New public `GET /auth/config` (`mode` = `pins`, `planner` or `both`, plus the OAuth endpoints and client IDs the Editor and Admin need for Authorization Code + PKCE). `POST /auth/login` answers `404 sso_only` when the server only accepts planner-004 sign-in. `Me` now lists every role and carries `school`.
- Pupil IDs stay IDs only: a planner-004 sign-in uses the DINO user ID (`sub`) as the person's ID; names and emails are never stored or logged. Design: `docs/AUTH-PLANNER-004.md`.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.18`.

## 0.2.17 - a new send replaces the old one (additive)
- Behaviour: when a pupil submits a file, their earlier files that are still waiting (`submitted` or `approved`) are cancelled with the reason "Replaced by a newer file (job-...)". The new file takes a new ticket at the back of the queue: the old place is not kept. A file already on a laser (`assigned`, `running`) and drafts are never touched, and a send that fails validation cancels nothing. An activity hand-in that pointed at the replaced file now points at the new one.
- `openapi.yaml`: `JobReceipt.replaced` lists what a submit replaced (`id`, `ticket`).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.17`.

## 0.2.16 - ignore layer (additive)
- `job.schema.json`: `objects[].layer` also accepts `ignore` (drawn in dark grey in the Editor). An Ignore shape is kept in the file but is never cut or scored: the Server leaves it out of the G-code, the estimate, the design size, the fit check and the material use, and a job with only Ignore shapes is refused ("nothing to cut"). The Editor leaves it out of DXF/SVG export and does not require it to be on the bed. Nothing changes for the Cutter, which only receives G-code.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.16`.

## 0.2.15 - design size in the queue (additive)
- `job.schema.json`: `estimate.extentMm` (`widthMm`, `heightMm`): the size of the design itself (the box around everything cut or scored, before kerf compensation), not the bed.
- `openapi.yaml`: `QueueEntry.extentMm` carries it, so a teacher approving a file, and a station's queue, can see how big each design is. The Server fills it in when it checks a job; older jobs have none.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.15`.

## 0.2.14 - stations on the Admin site (additive)
- `openapi.yaml`: `DELETE /machines/{machineId}` (school admin) removes a laser, its camera calibration and its station tokens; refused with `station_online` while its Cutter is connected and `station_in_use` while files are queued for it or being cut. `PUT /machines/{machineId}` with a new ID already added a laser; that is now documented. `GET /cutter/kinds` (school admin) says which Cutter downloads are on offer. `POST /cutter/package` takes `kind` (`practice` default, or `real`; `real` answers `409 cutter_not_built` until it has been built) and answers `kind: practice|real`.
- **Rename (Admin site only):** the response `kind` value `pretend` is now `practice`, and the practice download is `kerf-cutter-practice.zip`.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.14`.

## 0.2.13 - dotted lines (additive)
- New optional `dashMm` (mm, `0` or at least `0.1`; default `0` = solid line): the length of each dash and of each gap along a path, so a Score or Cut line can be dotted. Laser on for `dashMm`, off for `dashMm`, starting on at the path's start and restarting on every pass. It is set per shape in the job's `objects[].settings`, or as the material default in a preset's `cut` / `score` operation and `laserOverrides` patches. A per-shape value beats the material's. Tabs on a Cut outline stay uncut; the dashes only switch the laser off in more places.
- Server: the G-code emitter splits the path at each dash boundary and moves the gaps with `S0` (same as tabs). The Editor has no control for it yet.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.13`.

## 0.2.12 - real machine profiles (additive)
- `machine-profiles/`: the four placeholder profiles are replaced by the values measured in the spike (`docs/spike-results.md`, `spike/results/*/settings.txt`): stations 1 and 2 have a 400 x 415 mm bed, stations 3 and 4 a 355 x 390 mm bed (`$130`/`$131`), `$30` 1000, laser mode on, homing on, acceleration 1000 (stations 1, 2) or 500 (stations 3, 4) (`$120`/`$121`), max rate 8000 mm/min (the lower of `$110` 25000 and `$111` 8000), air assist M8 verified, USB UVC camera. Files renamed `station-N.json`; `placeholder` is now `false`. **Still assumed:** `originCorner` front-left (the spike did not check where the machine origin is), and `model` (null until the Falcon models are confirmed). Stations 3 and 4 also have a 38 mm Z axis; the profile has no field for it yet.
- Server: a database made with the placeholders gets the new profile on start-up unless a teacher already edited it (its `placeholder` is false) or it has a camera calibration to keep.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.12`.

## 0.2.11 - Cutter download (additive)
- `openapi.yaml`: `POST /cutter/package` (school admin; body `{station}`) makes a new station token for one of the school's lasers (returned once) and a download link valid for an hour, answering `{station, token, kind, downloadPath, fileName, expiresAt}`. The link (`GET /downloads/cutter/{link}/{name}`) needs no Authorization header (a browser link cannot send one) and the zip it serves holds no token. `kind` is `pretend` until the real Cutter exists: the package is then the pretend Cutter (`fake_cutter.py`), which connects like a laser but cuts nothing.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.11`.

## 0.2.10 - calibrate from squares the laser cuts (additive)
- `openapi.yaml`: `POST /stations/{id}/calibration-marks` (teacher) makes a job of 1 or 4 known squares (`centerX`, `centerY`, `sizeMm`, `spacingMm`, `layer` score or cut, `presetId`), pinned to that laser and already approved, and returns `{jobId, squares}` with each square's corners in bed mm in the order to click them. The teacher cuts it (Frame and Start with `skipQueue`, `allowUntested`) and clicks the corners in the camera picture, so the camera can be calibrated when the bed is bigger than the picture. `camera-calibration` now accepts 4 to 64 points (4 are fitted exactly; more by least squares). `GET /stations` carries `calibrated`.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.10`.

## 0.2.9 - camera alignment (additive)
- `openapi.yaml`: **camera calibration** per laser: `GET/PUT/DELETE /stations/{id}/camera-calibration` (a laser PC or teacher reads, a teacher writes; 404 `not_calibrated` until done). It stores the camera picture size, the four bed corners as clicked in the picture, and the camera-pixel -> bed-mm homography (row-major 3x3); the server re-projects the points and refuses a matrix that does not map them. **Placement**: `POST /jobs/{id}/placement` takes `station` and `matrix` (a rigid 2x3, move and turn only) which is applied to every object's matrix; the job becomes `absolute`, must still fit the bed, the earlier Frame is cleared, and only the job whose turn it is can be placed (a teacher may `skipQueue`).
- This is the first, approximate calibration (four clicked corners). The brief's accurate version (lens undistort + burned reference marks) can later replace the stored matrix without changing these endpoints.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.9`.

## 0.2.8 - schools (additive)
- `openapi.yaml`: **schools**. Every class, pupil, activity, file, laser, queue and material list belongs to one school, and nobody in a school can see or change another's (another school's class, file, laser or material answers 404). New roles: `admin` (everything in their school, including every teacher's classes, and managing staff) and `platform` (creates schools and their first admin; sees nothing inside a school). `GET/POST /schools` (platform), `GET /school`, `GET/POST /staff` and `DELETE /staff/{id}` (school admin: teachers, other admins and station tokens; a token is shown once). `GET /auth/me` now includes `school`. `ClassInfo` is unchanged.
- Class codes, pupil IDs and laser (station) IDs stay unique across the whole server (a pupil types the class code at login; a laser ID is also its station ID), so the second school to ask for a taken one is told to choose another. A station token can only connect as a laser registered to its own school. Material presets are per school: each new school starts with the placeholder list and edits its own.
- Databases made earlier move into a default school `main` on start-up (presets are rebuilt with a school key; nothing is lost).
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.8`.

## 0.2.7 - approval per class (additive)
- `openapi.yaml`: `ClassInfo.requireApproval` (default true). `POST /classes` takes it, and the new teacher endpoint `PUT /classes/{code}` changes it (and the label). When a class does not require approval, a pupil's submitted file goes straight into the queue (`approvedBy: auto`); otherwise it waits for a teacher as before. Files already waiting are not changed. Classes made before this gain the column as "requires approval".
- The server-wide `KERF_REQUIRE_APPROVAL=false` still switches approval off for everyone.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.7`.

## 0.2.6 - copy activities (additive)
- `openapi.yaml`: `POST /classes/{code}/activities-copy` copies activities from another of the teacher's classes (or duplicates within the class). Copies start hidden and without due dates; pupils' work and feedback are not copied.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.6`.

## 0.2.5 - activities and feedback (additive)
- `openapi.yaml`: teachers set **activities** for a class (`/classes/{code}/activities`, order, publish, archive) and see **progress** (`/classes/{code}/progress`), a pupil's work and files, and give **feedback** (`comment`, `revise`, `complete`). Pupils see their class's published activities (`/activities`) with status and feedback and hand in a file (`/activities/{id}/submit`). `ClassInfo.teacherId`: a class belongs to the teacher who created it; other teachers cannot see or change it (a class with no owner is shared).
- `job.schema.json`: optional `activityId` (the activity a file is for; the server checks the pupil's class has it).
- Server: databases made by an earlier version gain new columns automatically on start-up.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.5`.

## 0.2.4 - class login (additive)
- `openapi.yaml`: `POST /auth/login` (class code + pupil ID + PIN -> short-lived token), `POST /auth/logout`, teacher endpoints `GET/POST /classes`, `GET/POST /classes/{code}/pupils`, `DELETE /classes/{code}/pupils/{pupilId}`, `POST /pupils/{pupilId}/reset-pin`. Bearer tokens (teachers, stations, existing pupil tokens) keep working unchanged.
- Pupils are still identified by ID only; no names are stored. PINs are hashed.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.4`.

## 0.2.3 - station progress (additive)
- `openapi.yaml`: `Station.progress` (job id, line, total lines, estimated and actual seconds) so Station mode can show how far a cut has got.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.3`.

## 0.2.2 - ticket queue (additive)
- `openapi.yaml`: `GET /queue` (ordered ticket queue, `QueueEntry`), `POST /queue/{jobId}/move` (teacher reorders), `POST /jobs/{jobId}/defer` (let others go first); `assign` takes teacher-only `skipQueue` and can answer `not_your_turn`; `JobReceipt` carries `ticket` and `position`.
- `job.schema.json`: optional `ticket`.
- Behaviour: approved jobs are served first in, first out; a station can only frame or start the job that is next for it.
- `schemaVersion` constants, `info.version`, Editor documents moved to `0.2.2`.

## 0.2.1 - dimensions (additive)
- `job.schema.json`: optional `dimensions` array (linear and radial dimension annotations). They exist so a design can be read at a glance in the Editor and are saved with the job; the Server stores them and never uses them for G-code, estimates or bounds, and they are never sent to the Cutter.
- Every schema's `schemaVersion` constant, the OpenAPI `info.version` and Editor presets/job documents moved to `0.2.1`.

## 0.2.0 - server contract (additive)
Everything below is additive. The only change to existing data is the `schemaVersion` constant: set it to `0.2.0`.
- `openapi.yaml`:
  - Auth: `GET /auth/me`; roles are `pupil`, `teacher`, `station`.
  - DXF: `/dxf/cleanup` now assumes **centimetres** when `$INSUNITS` is missing (the Onshape default); `unitsOverride` accepts `mm`, `cm`, `inch`; the result reports the units used. New `POST /jobs/from-dxf` saves a cleaned DXF as a draft job.
  - Jobs: `PUT /jobs/{id}` (replace a draft), `POST /jobs/{id}/submit`, `/reject`, `/cancel`; approve takes an optional `station`.
  - Station flow: `POST /jobs/{id}/frame`, `POST /jobs/{id}/assign` (now requires `materialConfirmed`), `GET /stations`, `GET /stations/{id}`, `POST /stations/{id}/control`, `GET /stations/{id}/camera`, `GET /stations/{id}/logs`, `POST /stations/{id}/diagnostics/upload`.
  - Cutter WebSocket: new `CutterAck` and `CutterJobResult` messages; `run_job` and `control` carry `totalLines`, `estimatedS`, `bounds`, `jobId`; `hello` may carry `grblBanner`.
- `job.schema.json`: optional `source`, `warnings`, `statusReason`; optional per-object `settings` (power/speed/passes override, used by material test grids); `tabs.atLengthMm` is now defined (bed-space length from the object's start).
- Data schemas otherwise unchanged. Editor presets (`editor/src/presets.ts`) moved to `0.2.0` with this release.

## 0.1.0 - initial draft
- `machine-profile.schema.json`, `preset.schema.json`, `job.schema.json`.
- `openapi.yaml` API contract (REST + Cutter WebSocket envelope).
- Placeholder machine profiles for stations 1-4 (values unverified; replace from spike results).
