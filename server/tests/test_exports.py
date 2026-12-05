"""Exports of Kerf's own work and the kerf-admin deletion commands (dino-ums notice 2026-12-05, items 8 and 9)."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from sqlalchemy import select

from kerf_server.admin import main as kerf_admin
from kerf_server.models import AuditEvent, Job, School
from kerf_server.security import issue_token

from .conftest import auth
from .test_activities import act, make, post_job

API = "/api/v1"


def unzip(r) -> dict[str, object]:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip" and "attachment" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    return {n: (z.read(n).decode() if not n.endswith(".json") else json.loads(z.read(n))) for n in z.namelist()}


def world(client, tokens):
    heads = make(client, tokens)
    a = act(client, tokens)
    for pid, h in heads.items():
        assert post_job(client, h, pid, activity_id=a["id"]).status_code == 201
    post_job(client, heads["P001"], "P001")  # one not made for an activity
    return heads, a


class TestExports:
    def test_a_pupil_gets_only_their_own_work(self, client, tokens, app):
        heads, _ = world(client, tokens)
        files = unzip(client.get(f"{API}/exports/me", headers=heads["P001"]))
        assert {j["pupil_id"] for j in files["files.json"]} == {"P001"} and len(files["files.json"]) == 2
        assert "README.txt" in files
        with app.state.db.session() as s:
            ev = s.scalar(select(AuditEvent).where(AuditEvent.action == "export"))
            assert ev.actor_id == "P001" and ev.subject_id == "pupil" and ev.detail["files"] == 2

    def test_a_teacher_gets_their_classes(self, client, tokens):
        world(client, tokens)
        files = unzip(client.get(f"{API}/exports/classes", headers=auth(tokens["teacher"])))
        assert [c["code"] for c in files["classes.json"]] == ["9B-DT"]
        assert len(files["activities.json"]) == 1 and len(files["files.json"]) == 2  # the files made for its activity
        assert "label" not in files["classes.json"][0] and "join_code" not in files["classes.json"][0]  # no copies of UMS data

    def test_an_admin_gets_the_whole_school_and_others_cannot(self, client, tokens, app):
        world(client, tokens)
        admin = issue_token(app.state.db, "admin", "A001")
        files = unzip(client.get(f"{API}/exports/school", headers=auth(admin)))
        assert len(files["files.json"]) == 3 and "materials.json" in files and "lasers.json" in files and files["school.json"]["id"] == "main"
        dump = json.dumps(files, default=str)
        assert "pin_hash" not in dump and "password" not in dump.lower()
        assert client.get(f"{API}/exports/school", headers=auth(tokens["teacher"])).status_code == 403

    def test_exports_work_while_read_only(self, client, tokens, app, monkeypatch):
        heads, _ = world(client, tokens)
        from kerf_server import security

        monkeypatch.setattr(security, "school_data_state", lambda db, school: "read_only")
        assert post_job(client, heads["P001"], "P001").status_code == 403
        assert client.get(f"{API}/exports/me", headers=heads["P001"]).status_code == 200


class TestDeletion:
    @pytest.fixture(autouse=True)
    def _same_db(self, monkeypatch, settings):
        monkeypatch.setenv("KERF_DATA_DIR", str(settings.data_dir))  # kerf-admin opens the same database as the app

    def test_delete_a_person_dry_run_then_apply(self, client, tokens, app, capsys):
        world(client, tokens)
        assert kerf_admin(["delete-person", "P001"]) == 0
        out = capsys.readouterr().out
        assert "Dry run" in out and "files 2" in out
        with app.state.db.session() as s:
            assert s.scalar(select(Job).where(Job.pupil_id == "P001")) is not None
        assert kerf_admin(["delete-person", "P001", "--apply"]) == 0
        assert "Deleted" in capsys.readouterr().out
        with app.state.db.session() as s:
            assert s.scalar(select(Job).where(Job.pupil_id == "P001")) is None
            assert s.scalar(select(Job).where(Job.pupil_id == "P002")) is not None  # nobody else's
            assert s.scalar(select(AuditEvent).where(AuditEvent.action == "person_deleted")).subject_id == "P001"

    def test_delete_a_school_by_its_ums_group(self, client, tokens, app, capsys):
        world(client, tokens)
        with app.state.db.session() as s:
            s.get(School, "main").ums_group_id = "g-1"
        assert kerf_admin(["delete-school", "g-1", "--apply"]) == 0
        assert "Deleted" in capsys.readouterr().out
        with app.state.db.session() as s:
            assert s.get(School, "main") is None and s.scalar(select(Job)) is None

    def test_delete_a_school_never_linked_to_ums_by_its_kerf_id(self, client, tokens, app, capsys):
        world(client, tokens)
        assert kerf_admin(["delete-school", "--school", "main"]) == 0
        assert "Dry run" in capsys.readouterr().out
        with app.state.db.session() as s:
            assert s.get(School, "main") is not None
        assert kerf_admin(["delete-school", "--school", "main", "--apply"]) == 0
        with app.state.db.session() as s:
            assert s.get(School, "main") is None and s.scalar(select(Job)) is None

    def test_a_linked_school_is_not_deleted_by_its_kerf_id(self, client, tokens, app):
        world(client, tokens)
        with app.state.db.session() as s:
            s.get(School, "main").ums_group_id = "g-1"
        try:
            kerf_admin(["delete-school", "--school", "main", "--apply"])
        except SystemExit as e:
            assert "linked to UMS" in str(e)
        else:
            raise AssertionError("expected SystemExit")

    def test_unknown_group(self, client, tokens):
        try:
            kerf_admin(["delete-school", "nope"])
        except SystemExit as e:
            assert "No Kerf school" in str(e)
        else:
            raise AssertionError("expected SystemExit")
