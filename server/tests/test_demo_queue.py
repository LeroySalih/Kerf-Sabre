"""Demo files for the preview's queue (KERF_DEMO_QUEUE, demo_queue.py)."""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from kerf_server import demo_queue
from kerf_server.app import create_app
from kerf_server.config import Settings, replace_settings
from kerf_server.models import Job, MachineRow
from kerf_server.security import issue_token
from kerf_server.services_schools import create_school

from .conftest import auth


def _queue(c: TestClient, token: str) -> list[dict]:
    r = c.get("/api/v1/queue", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()["entries"] if isinstance(r.json(), dict) else r.json()


def test_off_by_default(client, tokens):
    assert _queue(client, tokens["teacher"]) == []


def test_preview_fills_each_school_once(settings: Settings):
    cfg = replace_settings(settings, demo_queue=True)
    app = create_app(cfg)
    with TestClient(app) as c:
        db = app.state.db
        teacher = issue_token(db, "teacher", "T001")
        entries = _queue(c, teacher)
        assert len(entries) == demo_queue.QUEUED
        assert all(e["estimatedS"] and e["pupilName"].endswith("(demo)") for e in entries)
        assert sum(1 for e in entries if e["station"]) == 1  # one file kept for one laser
        with db.session() as s:
            waiting_approval = s.scalars(select(Job).where(Job.status == "submitted")).all()
            assert len(waiting_approval) == len(demo_queue.DESIGNS) - demo_queue.QUEUED
            # a second start-up (every push to the preview) adds nothing while demo files still wait
            assert demo_queue.fill_school(s, cfg, "main") == 0
            # a new school with no laser gets one practice station, Station 1, and its own files, which only it can see
            create_school(s, "westfield-high")
        assert demo_queue.fill(db, cfg, "westfield-high") == {"westfield-high": len(demo_queue.DESIGNS)}
        with db.session() as s:
            rows = list(s.scalars(select(MachineRow).where(MachineRow.school_id == "westfield-high")))
            assert [(m.id, m.data["name"]) for m in rows] == [("westfield-high-station-1", "Station 1")]
        other = issue_token(db, "teacher", "T900", school="westfield-high")
        theirs = _queue(c, other)
        assert len(theirs) == demo_queue.QUEUED
        assert not {e["jobId"] for e in theirs} & {e["jobId"] for e in entries}


def test_refilled_once_the_demo_files_are_gone(settings: Settings):
    cfg = replace_settings(settings, demo_queue=True)
    app = create_app(cfg)
    with TestClient(app):
        db = app.state.db
        with db.session() as s:
            for j in s.scalars(select(Job)):
                j.status = "done"
        assert demo_queue.fill(db, cfg) == {"main": len(demo_queue.DESIGNS)}


def test_old_demo_lasers_become_station_1(settings: Settings):
    """An earlier preview gave a school two "Demo laser" stations; they are replaced by Station 1 and their files move to it."""
    cfg = replace_settings(settings, demo_queue=True)
    app = create_app(cfg)
    with TestClient(app):
        db = app.state.db
        with db.session() as s:
            create_school(s, "westfield-high")
            for n in (1, 2):
                s.add(MachineRow(id=f"westfield-high-demo-{n}", school_id="westfield-high", data={"id": f"westfield-high-demo-{n}", "name": f"Demo laser {n}"}))
            s.add(Job(id="job-old", pupil_id="demo1-westfield-high", school_id="westfield-high", status="approved", preset_id="mdf-3mm",
                      preset_version=1, station="westfield-high-demo-1", origin={"mode": "absolute"}, objects=[]))
        demo_queue.fill(db, cfg, "westfield-high")
        with db.session() as s:
            assert [m.id for m in s.scalars(select(MachineRow).where(MachineRow.school_id == "westfield-high"))] == ["westfield-high-station-1"]
            assert s.get(Job, "job-old").station == "westfield-high-station-1"
