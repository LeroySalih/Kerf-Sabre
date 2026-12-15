"""Made-up files in each school's laser queue, for the preview copy (kerf-preview) only, so changes to the queue and Station
pages can be seen without pupils sending real work. Turned on with KERF_DEMO_QUEUE=true (deploy/preview.compose.yml); never on
the live server.

A school whose queue holds no waiting demo file is given a fresh set: files waiting in the queue (one kept for a single laser)
and files waiting for a teacher's approval. A school with no laser gets one practice station, "Station 1", so the files can be sized, timed and cut with the practice Cutter.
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
from .models import Job, MachineRow, Person, School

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
#: How many of DESIGNS go straight into the queue; the rest wait for a teacher's approval.
QUEUED = 6


def _has_waiting_demo(s: Session, school: str) -> bool:
    return s.scalar(select(Job.id).where(Job.school_id == school, Job.pupil_id.like(f"{PREFIX}%"),
                                         Job.status.in_(("submitted", "approved", "assigned", "running"))).limit(1)) is not None


def station_id(school: str) -> str:
    return f"{school}-station-1"[:64]


def _demo_station(s: Session, cfg: Settings, school: str) -> None:
    """One practice station, "Station 1", for a school with no laser (copied from shared/machine-profiles), so its files can be
    checked, timed and cut with the practice Cutter (Admin site, Lasers, Download the practice Cutter). The two "Demo laser"
    stations an earlier preview made are replaced by it: files kept for them move to Station 1."""
    sid = station_id(school)
    old = [m for m in s.scalars(select(MachineRow).where(MachineRow.school_id == school)) if m.id.startswith(f"{school}-demo-")]
    if s.get(MachineRow, sid) is None and (old or not sp.list_machines(s, school)):
        profiles = sorted(Path(cfg.shared_dir, "machine-profiles").glob("*.json"))
        if profiles:
            m = json.loads(profiles[0].read_text())
            m["id"], m["name"] = sid, "Station 1"
            s.add(MachineRow(id=sid, school_id=school, data=m))
            s.flush()
    if s.get(MachineRow, sid) is None:
        return
    for row in old:
        for j in s.scalars(select(Job).where(Job.school_id == school, Job.station == row.id)):
            j.station = sid
        if j_on := s.scalar(select(Job.id).where(Job.framed_station == row.id).limit(1)):
            log.info("demo queue: school=%s keeps %s (file %s was framed on it)", school, row.id, j_on)
            continue
        sp.delete_machine(s, school, row.id)
    s.flush()


def _preset(s: Session, school: str) -> str | None:
    ids = [p["id"] for p in sp.list_latest_presets(s, school)]
    for want in ("mdf-3mm", "ply-3mm"):
        if want in ids:
            return want
    return ids[0] if ids else None


def fill_school(s: Session, cfg: Settings, school: str) -> int:
    """Give one school a fresh set of demo files unless its queue already holds one. Returns how many were added."""
    _demo_station(s, cfg, school)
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
