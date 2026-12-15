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
        assert sum(1 for e in entries if e["station"]) == 1
        # every demo pupil is in a group, so the queue's group filter has groups to offer
        assert all(e["pupilGroups"] for e in entries)
        assert {g["code"] for e in entries for g in e["pupilGroups"]} == set(demo_queue.GROUPS)  # one file kept for one laser
        with db.session() as s:
            waiting_approval = s.scalars(select(Job).where(Job.status == "submitted")).all()
            assert len(waiting_approval) == len(demo_queue.DESIGNS) - demo_queue.QUEUED
            # a second start-up (every push to the preview) adds nothing while demo files still wait
            assert demo_queue.fill_school(s, cfg, "main") == 0
            # a new school with no laser gets demo lasers and its own files, which only it can see
            create_school(s, "westfield-high")
        assert demo_queue.fill(db, cfg, "westfield-high") == {"westfield-high": len(demo_queue.DESIGNS)}
        with db.session() as s:
            assert [m.id for m in s.scalars(select(MachineRow).where(MachineRow.school_id == "westfield-high"))] == ["westfield-high-demo-1", "westfield-high-demo-2"]
        other = issue_token(db, "teacher", "T900", school="westfield-high")
        theirs = _queue(c, other)
        assert len(theirs) == demo_queue.QUEUED
        assert not {e["jobId"] for e in theirs} & {e["jobId"] for e in entries}
        assert {g["code"] for e in theirs for g in e["pupilGroups"]} == {f"{c}-westfield-high" for c in demo_queue.GROUPS}


def test_refilled_once_the_demo_files_are_gone(settings: Settings):
    cfg = replace_settings(settings, demo_queue=True)
    app = create_app(cfg)
    with TestClient(app):
        db = app.state.db
        with db.session() as s:
            for j in s.scalars(select(Job)):
                j.status = "done"
        assert demo_queue.fill(db, cfg) == {"main": len(demo_queue.DESIGNS)}


def test_files_from_an_earlier_start_get_their_groups(settings: Settings):
    """The first preview start made demo files before demo groups existed; the next start puts those pupils in groups."""
    from kerf_server.models import GroupMember, Pupil, SchoolClass

    cfg = replace_settings(settings, demo_queue=True)
    app = create_app(cfg)
    with TestClient(app):
        db = app.state.db
        with db.session() as s:
            for model in (GroupMember, Pupil, SchoolClass):
                for row in s.scalars(select(model)):
                    s.delete(row)
        assert demo_queue.fill(db, cfg) == {"main": 0}  # demo files still wait, so none are added
        with db.session() as s:
            assert len(list(s.scalars(select(GroupMember)))) == len(demo_queue.PUPILS) + 1
