"""`kerf-admin drop-copies`: delete Kerf's copies of identity and roster data once every school is in UMS (docs/AUTH-UMS.md).

Everything people, names, classes and memberships come from UMS; Kerf keeps only its own work keyed on UMS ids. This removes what
Kerf's own sign-in and groups left behind: staff accounts (emails, password hashes), emailed links, pending registrations, sign-in
identities other than UMS, group-code pupils and their memberships and join requests, DINO display names (`people`), people's
Kerf tokens (station and platform tokens stay), school codes and sign-in settings, and the join codes and teacher of UMS classes.

Dry run by default: it prints counts and changes nothing. `--apply` refuses while any school is not linked to a UMS group, does
it all in one transaction and writes one `audit_events` row (`copies_dropped`, counts only). Run `ums-migrate` (with `--pairs` and
`--export-unmatched`) and `ums-classes` first: a group-code pupil who was not moved keeps their files under the old ID, but can no
longer sign in. Output carries counts only.
"""
from __future__ import annotations

from sqlalchemy import text

from .db import Database
from .models import AuditEvent

PERSON_ROLES = "('pupil','teacher','admin','technician')"
#: (what, count SQL, change SQL)
STEPS: tuple[tuple[str, str, str], ...] = (
    ("staff accounts", 'SELECT COUNT(*) FROM "staff_accounts"', 'DELETE FROM "staff_accounts"'),
    ("emailed sign-in links", 'SELECT COUNT(*) FROM "sign_in_links"', 'DELETE FROM "sign_in_links"'),
    ("pending registrations", 'SELECT COUNT(*) FROM "pending_registrations"', 'DELETE FROM "pending_registrations"'),
    ("non-UMS sign-in identities", "SELECT COUNT(*) FROM \"identities\" WHERE provider <> 'ums'", "DELETE FROM \"identities\" WHERE provider <> 'ums'"),
    ("join requests", 'SELECT COUNT(*) FROM "join_requests"', 'DELETE FROM "join_requests"'),
    ("group memberships", 'SELECT COUNT(*) FROM "group_members"', 'DELETE FROM "group_members"'),
    ("group-code pupils", 'SELECT COUNT(*) FROM "pupils"', 'DELETE FROM "pupils"'),
    ("display names", 'SELECT COUNT(*) FROM "people"', 'DELETE FROM "people"'),
    ("people's Kerf tokens", f'SELECT COUNT(*) FROM "tokens" WHERE role IN {PERSON_ROLES}', f'DELETE FROM "tokens" WHERE role IN {PERSON_ROLES}'),
    ("school codes and sign-in settings", 'SELECT COUNT(*) FROM "schools" WHERE code IS NOT NULL OR sign_in IS NOT NULL',
     'UPDATE "schools" SET code = NULL, sign_in = NULL'),
    ("UMS classes' join codes and teachers", "SELECT COUNT(*) FROM \"classes\" WHERE source = 'ums' AND (join_code IS NOT NULL OR teacher_id IS NOT NULL)",
     "UPDATE \"classes\" SET join_code = NULL, teacher_id = NULL WHERE source = 'ums'"),
)


def unlinked_schools(s) -> list[str]:
    return [r[0] for r in s.execute(text('SELECT id FROM "schools" WHERE ums_group_id IS NULL ORDER BY id'))]


def run(db: Database, apply: bool = False, out=print) -> dict[str, int]:
    counts: dict[str, int] = {}
    with db.session() as s:
        left = unlinked_schools(s)
        for what, count_sql, _ in STEPS:
            counts[what] = int(s.execute(text(count_sql)).scalar_one())
        out(("Dropping" if apply else "Dry run (nothing is changed; add --apply)") + ": " + ", ".join(f"{n} {w}" for w, n in counts.items()))
        if left:
            out(f"  {len(left)} school(s) not linked to UMS yet: " + " ".join(left))
            if apply:
                s.rollback()
                raise SystemExit("Not changed: link every school first (kerf-admin ums-migrate --link SCHOOL=GROUP), or export and delete it.")
        if not apply:
            s.rollback()
            return counts
        for _, _, change_sql in STEPS:
            s.execute(text(change_sql))
        s.add(AuditEvent(school_id=None, actor_id="kerf-admin", action="copies_dropped", subject_id=None,
                         detail={k.replace(" ", "_").replace("'", ""): v for k, v in counts.items()}))
    return counts
