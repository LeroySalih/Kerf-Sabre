"""`kerf-admin ums-migrate`: Kerf people onto UMS person_ids, dry run first, re-runnable, IDs only."""
from __future__ import annotations

import io

from sqlalchemy import select

from kerf_server.config import Settings
from kerf_server.db import Database
from kerf_server.models import (GroupMember, Identity, Job, Pupil, School, SchoolClass, StaffAccount, UmsMigration)
from kerf_server.services_seed import seed
from kerf_server.ums_migrate import email_hash, read_map, run

DINO_ID = "aaaaaaaa-0000-0000-0000-000000000001"  # a DINO user: their Kerf ID is already their UMS person_id
STAFF_UMS = "bbbbbbbb-0000-0000-0000-000000000002"
PUPIL_UMS = "cccccccc-0000-0000-0000-000000000003"
GROUP = "11111111-1111-1111-1111-111111111111"


def world(tmp_path) -> Database:
    cfg = Settings.from_env(data_dir=tmp_path, auth_mode="pins")
    db = Database(cfg.db_url)
    db.create_all()
    seed(db, cfg)
    with db.session() as s:
        s.add(SchoolClass(code="9B", school_id="main", teacher_id="st-abc"))
        s.flush()
        s.add(StaffAccount(person_id="st-abc", school_id="main", email="Teacher@Westfield.example", role="teacher"))
        s.add(Pupil(pupil_id="P001", class_code="9B", pin_hash="x"))
        s.add(Pupil(pupil_id=DINO_ID, class_code="9B", pin_hash="x"))
        s.add(Pupil(pupil_id="P999", class_code="9B", pin_hash="x"))  # nobody in UMS
        s.flush()
        s.add_all([GroupMember(class_code="9B", pupil_id="P001"), GroupMember(class_code="9B", pupil_id=DINO_ID)])
        s.add(Identity(provider="dino", subject="dino-p001", person_id="P001", school_id="main"))  # P001 signed in with DINO as dino-p001
        s.add(Job(id="job-1", pupil_id="P001", school_id="main", status="draft", preset_id="x", preset_version=1, origin={}, objects=[],
                  approved_by="st-abc"))
    return db


def ums_map() -> io.StringIO:
    return io.StringIO("person_id,dino_user_id,email_sha256,group_id\n"
                       f"{DINO_ID},{DINO_ID},,{GROUP}\n"
                       f"{STAFF_UMS},,{email_hash('teacher@westfield.example')},{GROUP}\n"
                       f"{PUPIL_UMS},dino-p001,,{GROUP}\n")


def test_dry_run_changes_nothing_and_says_what_it_would_do(tmp_path):
    db = world(tmp_path)
    lines: list[str] = []
    p = run(db, read_map(ums_map()), [("main", GROUP)], apply=False, out=lines.append)
    assert p.already == [DINO_ID]
    assert sorted((o, n, h) for o, n, h in p.moves) == [("P001", PUPIL_UMS, "dino-id"), ("st-abc", STAFF_UMS, "email")]
    assert "P999" in p.unmatched
    text = "\n".join(lines)
    assert "Dry run" in text and "westfield" not in text.lower()  # never an email
    with db.session() as s:
        assert s.get(Pupil, "P001") is not None and s.get(School, "main").ums_group_id is None
        assert not s.scalars(select(UmsMigration)).all()


def test_apply_rekeys_everywhere_and_a_rerun_is_a_no_op(tmp_path):
    db = world(tmp_path)
    run(db, read_map(ums_map()), [("main", GROUP)], apply=True, out=lambda _: None)
    with db.session() as s:
        assert s.get(School, "main").ums_group_id == GROUP
        assert s.get(Pupil, "P001") is None and s.get(Pupil, PUPIL_UMS).class_code == "9B"
        assert s.get(GroupMember, ("9B", PUPIL_UMS)) is not None
        job = s.get(Job, "job-1")
        assert job.pupil_id == PUPIL_UMS and job.approved_by == STAFF_UMS
        assert s.get(StaffAccount, STAFF_UMS) is not None and s.get(SchoolClass, "9B").teacher_id == STAFF_UMS
        assert s.get(Identity, ("dino", "dino-p001")).person_id == PUPIL_UMS
        assert s.get(Identity, ("ums", PUPIL_UMS)) is not None and s.get(Identity, ("ums", DINO_ID)) is not None
        assert {m.old_id for m in s.scalars(select(UmsMigration))} == {"P001", "st-abc"}
    again = run(db, read_map(ums_map()), [("main", GROUP)], apply=True, out=lambda _: None)
    assert again.moves == [] and again.done_before == 2


def test_someone_already_using_the_target_id_is_a_conflict(tmp_path):
    db = world(tmp_path)
    with db.session() as s:
        s.add(Pupil(pupil_id=PUPIL_UMS, class_code="9B", pin_hash="x"))
    p = run(db, read_map(ums_map()), apply=True, out=lambda _: None)
    assert ("P001", PUPIL_UMS) in p.conflicts
    with db.session() as s:
        assert s.get(Pupil, "P001") is not None  # left alone


def test_one_email_for_two_ums_people_is_ambiguous(tmp_path):
    db = world(tmp_path)
    h = email_hash("teacher@westfield.example")
    m = read_map(io.StringIO(f"person_id,dino_user_id,email_sha256\n{STAFF_UMS},,{h}\ndddddddd-0000-0000-0000-000000000004,,{h}\n"))
    assert "st-abc" in run(db, m, out=lambda _: None).ambiguous


def test_group_filter_ignores_other_groups(tmp_path):
    m = read_map(ums_map(), group="99999999-9999-9999-9999-999999999999")
    assert not m.persons


def test_linking_takes_the_group_back_from_an_empty_school_a_sign_in_made(tmp_path):
    db = world(tmp_path)
    from kerf_server.models import PresetRow, Token, UmsSession
    from kerf_server.services_schools import create_school
    from kerf_server.ums import deadline

    with db.session() as s:
        made = create_school(s, "bisak-senior", "BISAK (Senior)", plan="paid")
        made.ums_group_id = GROUP
        s.add(Token(token_hash="h", role="admin", subject_id=DINO_ID, school_id="bisak-senior", method="ums"))
        s.add(UmsSession(id="x", stage="active", school_id="bisak-senior", person_id=DINO_ID, expires_at=deadline(minutes=5)))
    lines: list[str] = []
    run(db, read_map(ums_map()), [("main", GROUP)], apply=False, out=lines.append)
    with db.session() as s:
        assert s.get(School, "bisak-senior") is not None  # dry run: nothing changed
    run(db, read_map(ums_map()), [("main", GROUP)], apply=True, out=lines.append)
    assert "removed the empty school 'bisak-senior'" in "\n".join(lines)
    with db.session() as s:
        assert s.get(School, "bisak-senior") is None and s.get(School, "main").ums_group_id == GROUP
        assert not s.scalars(select(PresetRow).where(PresetRow.school_id == "bisak-senior")).all()
        assert not s.scalars(select(Token).where(Token.school_id == "bisak-senior")).all()


def test_a_school_with_work_is_never_removed(tmp_path):
    import pytest

    db = world(tmp_path)
    with db.session() as s:
        s.get(School, "main").ums_group_id = GROUP
        from kerf_server.services_schools import create_school

        create_school(s, "other", "Other")
    with pytest.raises(SystemExit):
        run(db, read_map(ums_map()), [("other", GROUP)], apply=True, out=lambda _: None)


def test_a_pair_moves_a_group_code_pupil_the_map_cannot_match(tmp_path):
    db = world(tmp_path)
    m = read_map(io.StringIO(ums_map().getvalue() + f"dddddddd-0000-0000-0000-000000000004,,,{GROUP}\n"))
    p = run(db, m, apply=False, out=lambda _: None, pairs={"P999": "dddddddd-0000-0000-0000-000000000004"})
    assert ("P999", "dddddddd-0000-0000-0000-000000000004", "pair") in p.moves and "P999" not in p.unmatched
    p = run(db, m, apply=True, out=lambda _: None, pairs={"P999": "dddddddd-0000-0000-0000-000000000004"})
    with db.session() as s:
        assert s.get(Pupil, "P999") is None and s.get(Pupil, "dddddddd-0000-0000-0000-000000000004") is not None


def test_a_pair_onto_someone_not_in_the_map_is_refused(tmp_path):
    db = world(tmp_path)
    p = run(db, read_map(ums_map()), apply=False, out=lambda _: None, pairs={"P999": "eeeeeeee-0000-0000-0000-000000000005"})
    assert "P999" in p.unmatched and not any(o == "P999" for o, _, _ in p.moves)


def test_unmatched_work_is_exported_and_left_in_place(tmp_path):
    import zipfile

    db = world(tmp_path)
    with db.session() as s:
        s.add(Job(id="job-9", pupil_id="P999", school_id="main", status="draft", preset_id="x", preset_version=1, origin={}, objects=[]))
    lines: list[str] = []
    run(db, read_map(ums_map()), apply=True, out=lines.append, export_dir=str(tmp_path / "out"))
    z = zipfile.ZipFile(tmp_path / "out" / "kerf-P999.zip")
    assert "job-9" in z.read("files.json").decode()
    with db.session() as s:
        assert s.get(Job, "job-9") is not None and s.get(Pupil, "P999") is not None


def test_pairs_csv():
    from kerf_server.ums_migrate import read_pairs

    assert read_pairs(io.StringIO("kerf_id,person_id\nP1,ABC\n\nP2 , def\n")) == {"P1": "abc", "P2": "def"}
