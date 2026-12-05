"""Move Kerf's existing people onto UMS person_ids (`kerf-admin ums-migrate`, docs/AUTH-UMS.md "Existing users").

UMS kept DINO's user ids as its person ids, so a person who signed in to Kerf with DINO already has the right ID and only needs noting.
Other people (staff with a Kerf email and password) are matched by the SHA-256 of their lower-cased email, so no email travels between
the servers. A match is re-keyed in every table that holds a person ID.

Dry run by default: it says what it would do and changes nothing. `--apply` makes the changes in one transaction and records each in
`ums_migrations`, so running it again only does what is left. Output and logs carry IDs and counts only, never names or emails.

The map is a CSV from the UMS server with the columns person_id, dino_user_id, email_sha256 (and optionally group_id); see the doc.
People Kerf cannot match (pupils on Kerf's own group codes, who never had a DINO account) are paired by hand: `--pair KERF_ID=PERSON_ID`
or `--pairs file.csv` (columns kerf_id, person_id). A pair wins over any other match. `--export-unmatched DIR` writes one zip of work per
person who is still unmatched, so nothing is lost when Kerf's own accounts go; their rows are left alone.
"""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from typing import Iterable, TextIO

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .db import Database
from .models import Identity, Pupil, School, StaffAccount, UmsMigration

#: Every column that holds a person's ID: (table, column, extra WHERE). Keep this up to date when a model gains one.
PERSON_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("tokens", "subject_id", "role IN ('pupil','teacher','admin','technician')"),
    ("staff_accounts", "person_id", ""), ("staff_accounts", "invited_by", ""),
    ("sign_in_links", "person_id", ""),
    ("jobs", "pupil_id", ""), ("jobs", "approved_by", ""),
    ("workspaces", "user_id", ""),
    ("job_events", "actor", ""),
    ("presets", "updated_by", ""),
    ("classes", "teacher_id", ""),
    ("audit_events", "actor_id", ""), ("audit_events", "subject_id", ""),
    ("group_members", "pupil_id", ""),
    ("join_requests", "pupil_id", ""), ("join_requests", "decided_by", ""),
    ("activities", "created_by", ""),
    ("activity_work", "pupil_id", ""),
    ("feedback", "pupil_id", ""), ("feedback", "teacher_id", ""),
    ("people", "person_id", ""),
    ("identities", "person_id", ""),
    ("ums_sessions", "person_id", ""),
)
#: Where Kerf's people are found (the columns above that only ever hold a person, never a station or school).
PEOPLE_SOURCES = (("staff_accounts", "person_id"), ("pupils", "pupil_id"), ("people", "person_id"), ("identities", "person_id"),
                  ("jobs", "pupil_id"), ("workspaces", "user_id"), ("classes", "teacher_id"), ("tokens", "subject_id"))


def email_hash(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


@dataclass
class Plan:
    already: list[str] = field(default_factory=list)  # Kerf IDs that are already UMS person_ids
    moves: list[tuple[str, str, str]] = field(default_factory=list)  # (old, new, matched_on)
    unmatched: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)  # an email hash with more than one UMS person
    conflicts: list[tuple[str, str]] = field(default_factory=list)  # (old, new) where new is already someone else in Kerf
    done_before: int = 0


@dataclass
class UmsMap:
    persons: set[str] = field(default_factory=set)
    by_dino: dict[str, str] = field(default_factory=dict)
    by_email: dict[str, set[str]] = field(default_factory=dict)


def read_map(f: TextIO, group: str | None = None) -> UmsMap:
    m = UmsMap()
    for row in csv.DictReader(f):
        pid = (row.get("person_id") or "").strip().lower()
        if not pid or (group and (row.get("group_id") or "").strip().lower() != group.lower()):
            continue
        m.persons.add(pid)
        dino = (row.get("dino_user_id") or "").strip().lower()
        if dino:
            m.by_dino[dino] = pid
        h = (row.get("email_sha256") or "").strip().lower()
        if h:
            m.by_email.setdefault(h, set()).add(pid)
    return m


def kerf_people(s: Session) -> set[str]:
    ids: set[str] = set()
    for table, col in PEOPLE_SOURCES:
        where = " WHERE role IN ('pupil','teacher','admin','technician')" if table == "tokens" else ""
        ids |= {r[0] for r in s.execute(text(f'SELECT DISTINCT "{col}" FROM "{table}"{where}')) if r[0]}
    return ids


def read_pairs(f: TextIO) -> dict[str, str]:
    """`kerf_id,person_id` rows (a header row is optional) -> {kerf_id: person_id}."""
    out: dict[str, str] = {}
    for row in csv.reader(f):
        if len(row) < 2 or not row[0].strip() or row[0].strip().lower() in ("kerf_id", "kerfid"):
            continue
        out[row[0].strip()] = row[1].strip().lower()
    return out


def plan(s: Session, m: UmsMap, pairs: dict[str, str] | None = None) -> Plan:
    p = Plan()
    pairs = pairs or {}
    p.done_before = len(s.scalars(select(UmsMigration)).all())
    ids = kerf_people(s)
    dino_of = {row.person_id: row.subject for row in s.scalars(select(Identity).where(Identity.provider == "dino"))}
    email_of = {row.person_id: email_hash(row.email) for row in s.scalars(select(StaffAccount)) if row.email}
    taken: set[str] = set()
    for kid in sorted(ids):
        low = kid.lower()
        if low in m.persons and low == kid:
            p.already.append(kid)
            continue
        target, how = None, ""
        if kid in pairs:
            target, how = pairs[kid], "pair"
            if m.persons and target not in m.persons:
                p.unmatched.append(kid)  # a typo in the pair, or a person of another group: never re-key onto an unknown id
                continue
        for d in (low, (dino_of.get(kid) or "").lower()):
            if target is None and d and d in m.by_dino:
                target, how = m.by_dino[d], "dino-id"
                break
        if target is None and kid in email_of:
            hits = m.by_email.get(email_of[kid], set())
            if len(hits) == 1:
                target, how = next(iter(hits)), "email"
            elif len(hits) > 1:
                p.ambiguous.append(kid)
                continue
        if target is None:
            p.unmatched.append(kid)
        elif target == kid:
            p.already.append(kid)
        elif target in ids or target in taken:
            p.conflicts.append((kid, target))
        else:
            taken.add(target)
            p.moves.append((kid, target, how))
    return p


def count_rows(s: Session, old: str) -> int:
    n = 0
    for table, col, where in PERSON_COLUMNS:
        extra = f" AND {where}" if where else ""
        n += s.execute(text(f'SELECT COUNT(*) FROM "{table}" WHERE "{col}" = :old{extra}'), {"old": old}).scalar_one()
    return n + s.execute(text('SELECT COUNT(*) FROM "pupils" WHERE "pupil_id" = :old'), {"old": old}).scalar_one()


def rekey(s: Session, old: str, new: str) -> int:
    """Re-key one person everywhere. The pupils row is copied under the new ID first, so the group membership's foreign key always holds."""
    n = 0
    pupil = s.get(Pupil, old)
    if pupil is not None:
        s.add(Pupil(pupil_id=new, class_code=pupil.class_code, pin_hash=pupil.pin_hash, failed_attempts=pupil.failed_attempts,
                    locked_until=pupil.locked_until, last_login=pupil.last_login, archived_at=pupil.archived_at, created_at=pupil.created_at))
        s.flush()
    for table, col, where in PERSON_COLUMNS:
        extra = f" AND {where}" if where else ""
        n += s.execute(text(f'UPDATE "{table}" SET "{col}" = :new WHERE "{col}" = :old{extra}'), {"old": old, "new": new}).rowcount or 0
    if pupil is not None:
        s.flush()
        s.delete(pupil)
        n += 1
    return n


def link_school(s: Session, school_id: str, group_id: str) -> str:
    row = s.get(School, school_id)
    if row is None:
        raise SystemExit(f"There is no school '{school_id}'.")
    other = s.scalar(select(School).where(School.ums_group_id == group_id, School.id != school_id))
    note = ""
    if other is not None:
        # A UMS sign-in before the link was made gave the group a new, empty school of its own: remove it and take the group over.
        if not _empty(s, other.id):
            raise SystemExit(f"UMS group {group_id} is already linked to school '{other.id}', which has data. Not changed.")
        _remove_empty_school(s, other.id)
        note = f" (removed the empty school '{other.id}' a sign-in had made for it; its people sign in again)"
    if row.ums_group_id == group_id:
        return f"school {school_id}: already linked to UMS group {group_id}"
    row.ums_group_id = group_id
    return f"school {school_id}: linked to UMS group {group_id}{note}"


#: A school's own work: if any of these has a row for it, the school is not empty.
WORK_TABLES = ("jobs", "classes", "machines", "staff_accounts", "join_requests")


def _empty(s: Session, school_id: str) -> bool:
    return all(s.execute(text(f'SELECT COUNT(*) FROM "{t}" WHERE school_id = :s'), {"s": school_id}).scalar_one() == 0 for t in WORK_TABLES)


def _remove_empty_school(s: Session, school_id: str) -> None:
    """Delete an empty school and what hangs off it (seeded materials, sessions, open tabs). Audit events are kept."""
    from .db import Base

    for table in Base.metadata.sorted_tables:
        if "school_id" in table.columns and table.name not in ("audit_events",):
            s.execute(text(f'DELETE FROM "{table.name}" WHERE school_id = :s'), {"s": school_id})
    s.execute(text('DELETE FROM "schools" WHERE id = :s'), {"s": school_id})


def run(db: Database, m: UmsMap, links: Iterable[tuple[str, str]] = (), apply: bool = False, out=print,
        pairs: dict[str, str] | None = None, export_dir: str | None = None) -> Plan:
    with db.session() as s:
        for school_id, group_id in links:
            out(("" if apply else "[dry run] ") + link_school(s, school_id, group_id))
            s.flush()
        p = plan(s, m, pairs)
        out(f"{'Applying' if apply else 'Dry run (nothing is changed; add --apply)'}: {len(p.already)} already UMS person_ids, "
            f"{len(p.moves)} to re-key, {len(p.unmatched)} not found in UMS, {len(p.ambiguous)} ambiguous, {len(p.conflicts)} conflicts"
            + (f" ({p.done_before} re-keyed by earlier runs)" if p.done_before else ""))
        for old, new, how in p.moves:
            rows = count_rows(s, old) if not apply else rekey(s, old, new)
            out(f"  {old} -> {new}  ({how}, {rows} rows)")
            if apply:
                s.add(UmsMigration(old_id=old, new_id=new, matched_on=how, rows=rows))
                _note_identity(s, new)
        if apply:
            for kid in p.already:
                _note_identity(s, kid)
        for kid in p.unmatched:
            out(f"  not found in UMS: {kid}" + (f"  ({count_rows(s, kid)} rows)" if not apply else ""))
        if export_dir and p.unmatched:
            from .services_exports import person_export

            for kid in p.unmatched:
                path = person_export(s, kid, export_dir)
                out(f"  exported {kid}'s work to {path}")
        for kid in p.ambiguous:
            out(f"  ambiguous (one email, several UMS people): {kid}")
        for old, new in p.conflicts:
            out(f"  conflict: {old} would become {new}, which Kerf already uses for someone else; left alone")
        if not apply:
            s.rollback()
    return p


def _note_identity(s: Session, person_id: str) -> None:
    if s.get(Identity, ("ums", person_id)) is not None:
        return
    school = s.execute(text('SELECT school_id FROM "identities" WHERE person_id = :p UNION SELECT school_id FROM "staff_accounts" WHERE person_id = :p'),
                       {"p": person_id}).first()
    if school is None:
        pupil = s.get(Pupil, person_id)
        if pupil is not None:
            from .services_classes import pupil_school

            school = (pupil_school(s, pupil),)
    if school is not None and school[0]:
        s.add(Identity(provider="ums", subject=person_id, person_id=person_id, school_id=school[0]))
