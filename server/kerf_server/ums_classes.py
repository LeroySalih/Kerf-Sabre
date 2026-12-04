"""Link Kerf's own classes to their UMS classes (`kerf-admin ums-classes`, docs/AUTH-UMS.md "Classes come from UMS").

After a school is linked to its UMS group, its classes and rosters come from UMS. Kerf's groups from before (made in Kerf, or
imported from DINO) still hold the activities, hand-ins and feedback, which point at the group's `code`. This links each old group
to its UMS class, so that code (and everything pointing at it) becomes the Kerf row of the UMS class:

- `source` becomes `ums`, `source_id` the UMS class id, the label the UMS class name; the join code and owner go (UMS decides both);
- Kerf's old member list for it is dropped (UMS has the roster) and pending join requests are declined;
- approval, laser group, archived and the activities are kept as they are.

Matching, in order: `--pair CODE=UMS_CLASS_ID`; a group imported from DINO by its DINO class id (UMS kept DINO's group ids as class
codes); the group's code equal to a UMS class code; its label equal to one UMS class's code or name. Two Kerf groups for one UMS class
are a conflict and left alone. If Kerf already made an empty row for that UMS class (a teacher opened it before this ran) the empty row
is removed and the old group takes its place; a row with its own activities or settings is a conflict.

Dry run unless `--apply`. Re-runnable: linked groups are skipped. Each link is an `AuditEvent` (`ums_class_linked`) holding the old
source, so nothing is lost. Output carries codes, ids and counts only. The map is a CSV from the UMS server: class_id, code, name,
group_id (no people in it).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from typing import Iterable, TextIO

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .db import Database, utcnow
from .models import Activity, AuditEvent, GroupMember, JoinRequest, School, SchoolClass

ACTOR = "kerf-admin"


@dataclass
class UmsClass:
    id: str
    code: str
    name: str


@dataclass
class ClassPlan:
    links: list[tuple[str, UmsClass, str]] = field(default_factory=list)  # (Kerf code, UMS class, matched on)
    replaces: dict[str, str] = field(default_factory=dict)  # UMS class id -> code of the empty row Kerf made for it
    unmatched: list[str] = field(default_factory=list)
    conflicts: list[tuple[str, str]] = field(default_factory=list)  # (Kerf code, why)
    done_before: int = 0


def read_classes(f: TextIO, group: str) -> list[UmsClass]:
    out = []
    for row in csv.DictReader(f):
        cid = (row.get("class_id") or row.get("id") or "").strip().lower()
        if not cid or (row.get("group_id") or "").strip().lower() != group.lower():
            continue
        code = (row.get("code") or "").strip()
        out.append(UmsClass(cid, code, (row.get("name") or "").strip() or code))
    return out


def _empty_row(s: Session, c: SchoolClass) -> bool:
    """A row Kerf made on first sight that nobody has used: no activities and the default settings."""
    has_activities = s.scalar(select(func.count()).select_from(Activity).where(Activity.class_code == c.code)) or 0
    return not has_activities and not c.laser and not c.archived and c.require_approval is not False


def plan(s: Session, school: str, classes: list[UmsClass], pairs: dict[str, str]) -> ClassPlan:
    p = ClassPlan()
    by_id = {u.id: u for u in classes}
    by_code: dict[str, list[UmsClass]] = {}
    by_name: dict[str, list[UmsClass]] = {}
    for u in classes:
        by_code.setdefault(u.code.casefold(), []).append(u)
        for key in {u.code.casefold(), u.name.casefold()}:
            by_name.setdefault(key, []).append(u)
    rows = list(s.scalars(select(SchoolClass).where(SchoolClass.school_id == school).order_by(SchoolClass.code)))
    taken: dict[str, str] = {}  # UMS id -> Kerf code chosen in this run
    for c in rows:
        if c.source == "ums":
            continue
        u, how = None, ""
        if c.code in pairs:
            u, how = by_id.get(pairs[c.code].lower()), "pair"
            if u is None:
                p.conflicts.append((c.code, f"--pair names {pairs[c.code]}, which is not a class of this UMS group"))
                continue
        elif c.source == "dino" and c.source_id and len(by_code.get(c.source_id.casefold(), [])) == 1:
            u, how = by_code[c.source_id.casefold()][0], "dino-id"
        elif len(by_code.get(c.code.casefold(), [])) == 1:
            u, how = by_code[c.code.casefold()][0], "code"
        elif c.label and len(by_name.get(c.label.strip().casefold(), [])) == 1:
            u, how = by_name[c.label.strip().casefold()][0], "name"
        if u is None:
            p.unmatched.append(c.code)
            continue
        if u.id in taken:
            p.conflicts.append((c.code, f"{taken[u.id]} also matches UMS class {u.code} ({u.id}); use --pair for one of them"))
            continue
        existing = s.scalar(select(SchoolClass).where(SchoolClass.school_id == school, SchoolClass.source == "ums", SchoolClass.source_id == u.id))
        if existing is not None:
            if not _empty_row(s, existing):
                p.conflicts.append((c.code, f"UMS class {u.code} is already linked to {existing.code}, which has its own activities or settings"))
                continue
            p.replaces[u.id] = existing.code
        taken[u.id] = c.code
        p.links.append((c.code, u, how))
    p.done_before = s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.school_id == school, AuditEvent.action == "ums_class_linked")) or 0
    return p


def link(s: Session, code: str, u: UmsClass, how: str, replaces: str | None) -> dict[str, int]:
    c = s.get(SchoolClass, code)
    assert c is not None
    if replaces:
        s.delete(s.get(SchoolClass, replaces))
        s.flush()
    members = s.execute(delete(GroupMember).where(GroupMember.class_code == code)).rowcount or 0
    declined = 0
    for r in s.scalars(select(JoinRequest).where(JoinRequest.class_code == code, JoinRequest.status == "pending")):
        r.status, r.decided_by, r.decided_at = "declined", ACTOR, utcnow()
        declined += 1
    s.add(AuditEvent(school_id=c.school_id, actor_id=ACTOR, action="ums_class_linked", subject_id=code,
                     detail={"ums_class": u.id, "ums_code": u.code, "matched_on": how, "from_source": c.source, "from_source_id": c.source_id,
                             "from_join_code": c.join_code, "from_teacher": c.teacher_id, "members_dropped": members,
                             "requests_declined": declined, "replaced_row": replaces}))
    c.source, c.source_id, c.label, c.join_code, c.teacher_id = "ums", u.id, (u.name or u.code)[:128], None, None
    return {"members": members, "requests": declined}


def run(db: Database, school: str, classes_csv: TextIO, pairs: Iterable[tuple[str, str]] = (), apply: bool = False, out=print) -> ClassPlan:
    with db.session() as s:
        row = s.get(School, school)
        if row is None:
            raise SystemExit(f"There is no school {school}.")
        if not row.ums_group_id:
            raise SystemExit(f"{school} is not linked to a UMS group yet: run ums-migrate --link {school}=<group id> first.")
        classes = read_classes(classes_csv, row.ums_group_id)
        p = plan(s, school, classes, {k.strip().upper(): v.strip() for k, v in pairs})
        out(("Applying" if apply else "Dry run (nothing changed; add --apply)") + f": {school}, {len(classes)} UMS classes in the map, "
            f"{len(p.links)} to link, {len(p.unmatched)} not matched, {len(p.conflicts)} conflicts"
            + (f" ({p.done_before} linked by earlier runs)" if p.done_before else ""))
        for code, u, how in p.links:
            extra = f", replaces the empty row {p.replaces[u.id]}" if u.id in p.replaces else ""
            if apply:
                n = link(s, code, u, how, p.replaces.get(u.id))
                out(f"  {code} -> UMS {u.code} ({u.id})  ({how}{extra}; {n['members']} old members dropped, {n['requests']} requests declined)")
            else:
                members = s.scalar(select(func.count()).select_from(GroupMember).where(GroupMember.class_code == code)) or 0
                acts = s.scalar(select(func.count()).select_from(Activity).where(Activity.class_code == code)) or 0
                out(f"  {code} -> UMS {u.code} ({u.id})  ({how}{extra}; keeps {acts} activities, drops {members} old members)")
        for code in p.unmatched:
            out(f"  not matched: {code} (link it with --pair {code}=<UMS class id>; until then it stays one of Kerf's own groups)")
        for code, why in p.conflicts:
            out(f"  conflict: {code}: {why}; left alone")
        if not apply:
            s.rollback()
    return p
