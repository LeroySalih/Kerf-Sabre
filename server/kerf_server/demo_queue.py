"""Made-up files in each school's laser queue, for the preview copy (kerf-preview) only, so changes to the queue and Station
pages can be seen without pupils sending real work. Turned on with KERF_DEMO_QUEUE=true (deploy/preview.compose.yml); never on
the live server.

A school whose queue holds no waiting demo file is given a fresh set: files waiting in the queue (one kept for a single laser)
and files waiting for a teacher's approval. A school with no laser gets two demo lasers, so the files can be sized and timed.
The pupils are made-up IDs (`demo…`) with made-up names marked "(demo)"; no real pupil's name or work is used.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services_jobs as sj
from . import services_presets as sp
from . import services_queue as queue
from .config import Settings
from .db import Database, utcnow
from .models import GroupMember, Job, MachineRow, Person, Pupil, School, SchoolClass

log = logging.getLogger("kerf.demo")

PREFIX = "demo"
ACTOR = "demo-teacher"
#: Made-up pupils (first name and initial, marked as demo so nobody mistakes them for real pupils).
PUPILS = ("Ava M. (demo)", "Omar K. (demo)", "Lena S. (demo)", "Yusuf A. (demo)", "Maya R. (demo)", "Theo B. (demo)", "Noor H. (demo)", "Sam P. (demo)")


def pupil_id(n: int, school: str) -> str:
    return f"{PREFIX}{n + 1}-{school}"[:64]


def _rect(oid: str, x: float, y: float, w: float, h: float, layer: str = "cut") -> dict[str, Any]:
    pts = [(x + w, y), (x + w, y + h), (x, y + h), (x, y)]
    return {"id": oid, "layer": layer, "closed": True, "start": [x, y], "segments": [{"type": "line", "to": list(p)} for p in pts],
            "matrix": [1, 0, 0, 1, 0, 0]}


def _circle(oid: str, cx: float, cy: float, r: float, layer: str = "cut") -> dict[str, Any]:
    return {"id": oid, "layer": layer, "closed": True, "start": [cx + r, cy],
            "segments": [{"type": "arc", "to": [cx - r, cy], "center": [cx, cy], "clockwise": False},
                         {"type": "arc", "to": [cx + r, cy], "center": [cx, cy], "clockwise": False}],
            "matrix": [1, 0, 0, 1, 0, 0]}


def _polygon(oid: str, pts: list[tuple[float, float]], layer: str = "cut") -> dict[str, Any]:
    return {"id": oid, "layer": layer, "closed": True, "start": list(pts[-1]), "segments": [{"type": "line", "to": list(p)} for p in pts],
            "matrix": [1, 0, 0, 1, 0, 0]}


def _star(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    return [(cx + (r if i % 2 == 0 else r * 0.45) * math.cos(math.pi / 2 + i * math.pi / 5),
             cy + (r if i % 2 == 0 else r * 0.45) * math.sin(math.pi / 2 + i * math.pi / 5)) for i in range(10)]


#: (file name, objects) — simple designs of different sizes, so cutting times differ.
DESIGNS: tuple[tuple[str, list[dict[str, Any]]], ...] = (
    ("Keyring", [_rect("o1", 20, 20, 60, 30), _circle("o2", 30, 35, 4)]),
    ("Coaster", [_circle("o1", 70, 70, 45), _rect("o2", 45, 45, 50, 50, "score")]),
    ("Name plate", [_rect("o1", 20, 20, 160, 45), _rect("o2", 30, 30, 140, 25, "score")]),
    ("Box side", [_rect("o1", 20, 20, 120, 80), _circle("o2", 80, 60, 15)]),
    ("Star decoration", [_polygon("o1", _star(70, 70, 50)), _circle("o2", 70, 105, 3)]),
    ("Phone stand", [_polygon("o1", [(20, 20), (140, 20), (140, 30), (60, 30), (110, 120), (95, 120), (40, 30), (20, 30)])]),
    ("Bookmark", [_rect("o1", 20, 20, 40, 150), _circle("o2", 40, 155, 4), _rect("o3", 25, 30, 30, 100, "score")]),
    ("Clock face", [_circle("o1", 110, 110, 90), _circle("o2", 110, 110, 4)] + [_circle(f"t{i}", 110 + 75 * math.cos(i * math.pi / 6), 110 + 75 * math.sin(i * math.pi / 6), 3, "score") for i in range(12)]),
)
#: Made-up groups the demo pupils are in (pupil n is in GROUPS[n % 3]; the first pupil is in two), so the queue's group filter
#: has something to show. A code already used by another school gets the school's id added (class codes are unique server-wide).
GROUPS = ("Y7-DEMO", "Y8-DEMO", "Y9-DEMO")
#: How many of DESIGNS go straight into the queue; the rest wait for a teacher's approval.
QUEUED = 6


def _group_code(s: Session, school: str, code: str) -> str:
    row = s.get(SchoolClass, code)
    if row is None or row.school_id == school:
        return code
    return f"{code}-{school}"[:32]


def _demo_groups(s: Session, school: str) -> None:
    """Put the demo pupils in made-up groups (Kerf's own groups, with a pupil row that cannot sign in). Safe to run again."""
    codes = []
    for code in GROUPS:
        code = _group_code(s, school, code)
        if s.get(SchoolClass, code) is None:
            s.add(SchoolClass(code=code, school_id=school, require_approval=True, archived=False, source="manual", laser=True))
        codes.append(code)
    s.flush()
    for n in range(len(PUPILS)):
        pid = pupil_id(n, school)
        mine = [codes[n % len(codes)]] + ([codes[1]] if n == 0 else [])
        if s.get(Pupil, pid) is None:
            s.add(Pupil(pupil_id=pid, class_code=mine[0], pin_hash="!demo (no sign-in)"))
            s.flush()
        for code in mine:
            if s.get(GroupMember, (code, pid)) is None:
                s.add(GroupMember(class_code=code, pupil_id=pid))
    s.flush()


def _has_waiting_demo(s: Session, school: str) -> bool:
    return s.scalar(select(Job.id).where(Job.school_id == school, Job.pupil_id.like(f"{PREFIX}%"),
                                         Job.status.in_(("submitted", "approved", "assigned", "running"))).limit(1)) is not None


def _demo_lasers(s: Session, cfg: Settings, school: str) -> None:
    """Two demo lasers for a school with none (copied from shared/machine-profiles), so its files can be checked and timed.
    A short-lived version (f10ce56, reverted) swapped them for one "Station 1" (`<school>-station-1`); that swap is undone here:
    the demo lasers come back, files kept for Station 1 move to Demo laser 1, and Station 1 goes (unless a file is framed on it
    or being cut there)."""
    swapped = s.get(MachineRow, f"{school}-station-1"[:64])
    if swapped is not None and (swapped.school_id != school or (swapped.data or {}).get("name") != "Station 1"):
        swapped = None
    if sp.list_machines(s, school) and swapped is None:
        return
    profiles = sorted(Path(cfg.shared_dir, "machine-profiles").glob("*.json"))[:2]
    for n, f in enumerate(profiles, 1):
        m = json.loads(f.read_text())
        mid = f"{school}-demo-{n}"[:64]
        if s.get(MachineRow, mid) is not None:
            continue
        m["id"], m["name"] = mid, f"Demo laser {n}"
        s.add(MachineRow(id=mid, school_id=school, data=m))
    s.flush()
    if swapped is not None and s.get(MachineRow, f"{school}-demo-1"[:64]) is not None:
        demo1 = f"{school}-demo-1"[:64]
        for j in s.scalars(select(Job).where(Job.school_id == school, Job.station == swapped.id, Job.status.in_(("draft", "submitted", "approved")))):
            j.station = demo1
        framed = s.scalar(select(Job.id).where(Job.framed_station == swapped.id, Job.status == "approved").limit(1))
        if framed:
            log.info("demo queue: school=%s keeps %s (file %s is framed on it)", school, swapped.id, framed)
            return
        try:
            with s.begin_nested():
                sp.delete_machine(s, school, swapped.id)
        except Exception as exc:
            log.info("demo queue: school=%s keeps %s: %s", school, swapped.id, getattr(exc, "message", exc))


def _preset(s: Session, school: str) -> str | None:
    ids = [p["id"] for p in sp.list_latest_presets(s, school)]
    for want in ("mdf-3mm", "ply-3mm"):
        if want in ids:
            return want
    return ids[0] if ids else None


def fill_school(s: Session, cfg: Settings, school: str) -> int:
    """Give one school a fresh set of demo files unless its queue already holds one. Returns how many were added."""
    _demo_groups(s, school)  # also for demo files an earlier start made before the groups existed
    _demo_lasers(s, cfg, school)  # also undoes the Station 1 swap while demo files wait
    if _has_waiting_demo(s, school):
        return 0
    machines = sp.list_machines(s, school)
    preset = _preset(s, school)
    if not machines or preset is None:
        log.info("demo queue: school=%s has no laser or material, nothing added", school)
        return 0
    p = sp.latest_preset(s, school, preset)
    for n, name in enumerate(PUPILS):
        pid = pupil_id(n, school)
        row = s.get(Person, pid)
        if row is None:
            s.add(Person(person_id=pid, school_id=school, display_name=name, updated_at=utcnow()))
    added = 0
    for n, (name, objects) in enumerate(DESIGNS):
        station = machines[0]["id"] if n == 2 else None  # one file is kept for a single laser
        j = Job(id=sj.new_id(), pupil_id=pupil_id(n % len(PUPILS), school), school_id=school, status="draft", source="editor",
                preset_id=p["id"], preset_version=p["version"], station=station, name=name, origin={"mode": "absolute"},
                objects=json.loads(json.dumps(objects)), dimensions=[], warnings=[])
        s.add(j)
        s.flush()
        sj.event(s, j.id, ACTOR, "created", {"source": "demo"})
        try:
            sj.validate_for_cutting(s, j, cfg)
        except Exception as exc:  # a design that does not fit a school's laser is skipped, never a failed start-up
            log.info("demo queue: school=%s skipped %s: %s", school, name, getattr(exc, "message", exc))
            s.delete(j)
            s.flush()
            continue
        j.status = "submitted"
        sj.event(s, j.id, ACTOR, "submitted")
        if n < QUEUED:
            j.status, j.approved_by = "approved", ACTOR
            queue.enqueue(s, j)
            sj.event(s, j.id, ACTOR, "approved", {"demo": True})
        added += 1
    log.info("demo queue: school=%s files=%d", school, added)
    return added


def fill_school_safely(s: Session, cfg: Settings, school: str) -> int:
    """fill_school inside a savepoint: a failure is logged and undone, never a failed sign-in."""
    try:
        with s.begin_nested():
            return fill_school(s, cfg, school)
    except Exception:
        log.exception("demo queue: school=%s failed", school)
        return 0


def fill(db: Database, cfg: Settings, school: str | None = None) -> dict[str, int]:
    """Top up every school's queue (or one school's). Never raises: demo data must not stop the server starting."""
    out: dict[str, int] = {}
    with db.session() as s:
        ids = [school] if school else list(s.scalars(select(School.id).order_by(School.id)))
    for sid in ids:
        try:
            with db.session() as s:
                out[sid] = fill_school(s, cfg, sid)
        except Exception:
            log.exception("demo queue: school=%s failed", sid)
            out[sid] = 0
    return out
