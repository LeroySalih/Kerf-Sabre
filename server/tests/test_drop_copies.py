"""`kerf-admin drop-copies`: Kerf's copies of people and memberships go once every school is in UMS; dry run first, counts only."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from kerf_server.config import Settings
from kerf_server.db import Database
from kerf_server.drop_copies import run
from kerf_server.models import AuditEvent, GroupMember, Identity, Job, Pupil, School, SchoolClass, StaffAccount
from kerf_server.services_seed import seed


def world(tmp_path) -> Database:
    cfg = Settings.from_env(data_dir=tmp_path, auth_mode="pins")
    db = Database(cfg.db_url)
    db.create_all()
    seed(db, cfg)
    with db.session() as s:
        s.add(SchoolClass(code="9B", school_id="main", teacher_id="st-abc", join_code="9B"))
        s.flush()
        s.add(StaffAccount(person_id="st-abc", school_id="main", email="teacher@westfield.example", role="teacher"))
        s.add(Pupil(pupil_id="P001", class_code="9B", pin_hash="x"))
        s.flush()
        s.add(GroupMember(class_code="9B", pupil_id="P001"))
        s.add(Identity(provider="dino", subject="d1", person_id="P001", school_id="main"))
        s.add(Identity(provider="ums", subject="u1", person_id="u1", school_id="main"))
        s.add(Job(id="job-1", pupil_id="P001", school_id="main", status="draft", preset_id="x", preset_version=1, origin={}, objects=[]))
    return db


def test_dry_run_counts_and_changes_nothing(tmp_path):
    db = world(tmp_path)
    lines: list[str] = []
    counts = run(db, apply=False, out=lines.append)
    assert counts["staff accounts"] == 1 and counts["group-code pupils"] == 1 and counts["non-UMS sign-in identities"] == 1
    assert "Dry run" in lines[0] and "westfield" not in "\n".join(lines)
    with db.session() as s:
        assert s.get(Pupil, "P001") is not None and s.scalars(select(StaffAccount)).first() is not None


def test_apply_refuses_while_a_school_is_not_in_ums(tmp_path):
    db = world(tmp_path)
    with pytest.raises(SystemExit):
        run(db, apply=True, out=lambda _: None)
    with db.session() as s:
        assert s.get(Pupil, "P001") is not None


def test_apply_drops_the_copies_and_keeps_the_work(tmp_path):
    db = world(tmp_path)
    with db.session() as s:
        s.get(School, "main").ums_group_id = "11111111-1111-1111-1111-111111111111"
    run(db, apply=True, out=lambda _: None)
    with db.session() as s:
        assert s.get(Pupil, "P001") is None and not s.scalars(select(StaffAccount)).all() and not s.scalars(select(GroupMember)).all()
        assert [i.provider for i in s.scalars(select(Identity))] == ["ums"]
        assert s.get(School, "main").code is None
        assert s.get(Job, "job-1") is not None  # the work stays
        assert s.scalars(select(AuditEvent).where(AuditEvent.action == "copies_dropped")).first() is not None
