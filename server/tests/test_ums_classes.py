"""Classes come from UMS (docs/AUTH-UMS.md): class lists, rosters, PINs, activities and approval for a UMS-linked school, and
`kerf-admin ums-classes`, which links Kerf's old groups to their UMS classes. No network: a fake Keycloak and UMS."""
from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from kerf_server.app import create_app
from kerf_server.config import Settings
from kerf_server.db import Database
from kerf_server.models import Activity, AuditEvent, GroupMember, JoinRequest, Pupil, School, SchoolClass
from kerf_server.services_seed import seed
from kerf_server.ums_classes import run as link_classes

from .conftest import auth
from .test_ums import G1, UMS, FakeIdentity, sign_in, ums_settings  # noqa: F401  (fixture)

C1, C2, C3 = "c1111111-0000-0000-0000-000000000001", "c2222222-0000-0000-0000-000000000002", "c3333333-0000-0000-0000-000000000003"
TEACHER, OTHER, ADMIN = "t0000000-0000-0000-0000-000000000001", "t0000000-0000-0000-0000-000000000002", "a0000000-0000-0000-0000-000000000001"
PUPIL, PUPIL2 = "p0000000-0000-0000-0000-000000000001", "p0000000-0000-0000-0000-000000000002"


class FakeUmsClasses(FakeIdentity):
    """Adds UMS's class endpoints: /v1/me/classes, /v1/classes/{id}/members, new PIN pupils, new PINs."""

    def __init__(self):
        super().__init__()
        self.classes = {C1: {"code": "26-8D-DT", "name": "8D Design"}, C2: {"code": "26-9A-DT", "name": "9A Design"}}
        self.teachers = {C1: {TEACHER}, C2: {OTHER}}
        self.pupils = {C1: {PUPIL: ("Zoe", "Adams", "zad1")}, C2: {PUPIL2: ("Ben", "Cole", "bco1")}}
        self.made = 0
        self.waiting = {C1: {PUPIL2: ("Ben", "Cole")}}
        self.decided: list[tuple] = []

    def be(self, person: str, caps: list) -> None:
        self.person, self.caps[G1] = person, caps

    def _ctx(self, headers) -> dict:
        import jwt

        return jwt.decode(headers["Authorization"][7:], options={"verify_signature": False})

    def __call__(self, method, url, headers, body):
        path = url.split("?")[0]
        if path == f"{UMS}/v1/classes" and method == "POST":
            self.calls.append(f"{method} {path}")
            ctx = self._ctx(headers)
            b = json.loads(body)
            cid = f"c9999999-0000-0000-0000-{len(self.classes):012d}"
            self.classes[cid] = {"code": f"26-{b['name'][:3].upper()}", "name": b["name"], "join_code": "JN4K7", "join_link": f"https://ums.test/join/{cid}",
                                 "school_asked": b.get("school_id")}
            self.teachers[cid] = {ctx["sub"]}
            self.pupils[cid] = {}
            return 201, {"id": cid, **{k: v for k, v in self.classes[cid].items() if k != "school_asked"}}
        if not path.startswith(f"{UMS}/v1/me/classes") and not path.startswith(f"{UMS}/v1/classes/") and not path.startswith(f"{UMS}/v1/persons/"):
            return super().__call__(method, url, headers, body)
        self.calls.append(f"{method} {path}")
        ctx = self._ctx(headers)
        me = ctx["sub"]
        admin = any(c.get("r") == "school_admin" for c in ctx["caps"])
        if path == f"{UMS}/v1/me/classes":
            rows = [{"id": cid, **c, "role": "teacher", "school_id": "s1"} for cid, c in self.classes.items() if me in self.teachers.get(cid, set())]
            rows += [{"id": cid, **c, "role": "pupil", "school_id": "s1"} for cid, c in self.classes.items() if me in self.pupils.get(cid, {})]
            return 200, {"classes": rows}
        parts = path[len(UMS):].split("/")  # ['', 'v1', 'classes', id, ...]
        if parts[2] == "persons" and parts[4] == "password":
            if any(parts[3] in p and p[parts[3]][2].startswith("pin") for p in self.pupils.values()):
                return 409, {"error": "pin_pupil"}
            return 200, {"temporary_password": "river-tiger-42"}
        if parts[2] == "persons" and parts[4] == "pin":
            if not any(parts[3] in p for p in self.pupils.values()):
                return 403, {"error": "forbidden"}
            return 200, {"username": f"wfh.{[p[parts[3]][2] for p in self.pupils.values() if parts[3] in p][0]}", "pin": "4821"}
        cid = parts[3]
        if cid not in self.classes:
            return 404, {"error": "not_found"}
        if not admin and me not in self.teachers.get(cid, set()):
            return 403, {"error": "forbidden"}
        if parts[4] == "join-requests" and method == "GET":
            return 200, {"requests": [{"person_id": pid, "given_name": g, "family_name": f, "email": "x@y.example", "requested_at": "2026-12-05T09:00:00Z"}
                                      for pid, (g, f) in self.waiting.get(cid, {}).items()]}
        if parts[4] == "join-requests" and method == "POST":
            pid, verdict = parts[5], parts[6]
            if pid not in self.waiting.get(cid, {}):
                return 404, {"error": "not_found"}
            g, f = self.waiting[cid].pop(pid)
            self.decided.append((cid, pid, verdict))
            if verdict == "approve":
                self.pupils[cid][pid] = (g, f, "bco1")
            return 200, {"ok": True}
        if parts[4] == "members" and method == "GET":
            members = [{"person_id": t, "given_name": "Ms", "family_name": "Noor", "role": "teacher", "email": "noor@westfield.example", "username": None,
                        "pupil_code": None} for t in self.teachers[cid]]
            members += [{"person_id": pid, "given_name": g, "family_name": f, "role": "pupil", "email": None, "username": f"wfh.{code}", "pupil_code": code}
                        for pid, (g, f, code) in self.pupils[cid].items()]
            return 200, {"class": {"id": cid, **self.classes[cid]}, "capacity": "teacher", "members": members}
        if parts[4] == "pupils" and method == "POST":
            out = []
            for p in json.loads(body):
                code = p.get("pupil_id") or f"new{self.made}"
                if any(code == v[2] for pl in self.pupils.values() for v in pl.values()):
                    return 409, {"error": "pupil_id_taken"}
                self.made += 1
                pid = f"p9999999-0000-0000-0000-{self.made:012d}"
                self.pupils[cid][pid] = (p["given_name"], p.get("family_name"), code)
                out.append({"person_id": pid, "school_code": "wfh", "pupil_id": code, "username": f"wfh.{code}", "pin": "1234"})
            return 201, {"pupils": out}
        return 404, {"error": "not_found"}


TEACHER_CAPS = [{"r": "teacher", "school": "s1", "classes": [C1]}]
OTHER_CAPS = [{"r": "teacher", "school": "s1", "classes": [C2]}]
ADMIN_CAPS = [{"r": "school_admin", "school": "s1"}]
PUPIL_CAPS = [{"r": "pupil", "school": "s1", "classes": [C1]}]


@pytest.fixture()
def idp():
    return FakeUmsClasses()


@pytest.fixture()
def c(ums_settings, idp):  # noqa: F811
    app = create_app(ums_settings)
    app.state.ums.http = idp
    with TestClient(app, base_url="https://kerf.test") as client:
        client.app_ref = app
        yield client


def as_(c, idp, person, caps) -> dict:
    idp.be(person, caps)
    return auth(sign_in(c))


def code_of(c, h, ums_id=C1) -> str:
    assert c.get("/api/v1/classes", headers=h).status_code == 200
    with c.app_ref.state.db.session() as s:
        return s.scalar(select(SchoolClass.code).where(SchoolClass.source == "ums", SchoolClass.source_id == ums_id))


class TestTeachers:
    def test_a_teacher_sees_their_ums_classes(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        rows = c.get("/api/v1/classes", headers=h).json()
        assert [(r["label"], r["source"], r["pupilCount"], r["joinCode"]) for r in rows] == [("8D Design", "ums", None, None)]
        assert rows[0]["requireApproval"] is True and rows[0]["laser"] is False

    def test_the_roster_comes_from_ums_with_names_and_no_emails(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        r = c.get(f"/api/v1/classes/{code_of(c, h)}/pupils", headers=h)
        assert r.status_code == 200
        assert r.json() == [{"pupilId": PUPIL, "pupilCode": "zad1", "lastLogin": None, "locked": False, "groups": [code_of(c, h)], "displayName": "Zoe Adams"}]
        assert "@" not in r.text and "wfh." not in r.text  # emails and usernames never leave Kerf's UMS client
        with c.app_ref.state.db.session() as s:
            assert not s.scalars(select(GroupMember)).all() and not s.scalars(select(Pupil)).all()  # nothing stored

    def test_another_teachers_class_is_not_found(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        h2 = as_(c, idp, OTHER, OTHER_CAPS)
        assert c.get(f"/api/v1/classes/{code}/pupils", headers=h2).status_code == 404
        assert c.put(f"/api/v1/classes/{code}", json={"requireApproval": False}, headers=h2).status_code == 404
        assert c.get(f"/api/v1/classes/{code}/activities", headers=h2).status_code == 404

    def test_an_admin_sees_every_class_kerf_has_seen(self, c, idp):
        code_of(c, as_(c, idp, TEACHER, TEACHER_CAPS))  # Kerf sees the class when its teacher opens the list
        h = as_(c, idp, ADMIN, ADMIN_CAPS)
        rows = c.get("/api/v1/classes", headers=h).json()
        assert [r["label"] for r in rows] == ["8D Design"]
        assert c.get(f"/api/v1/classes/{rows[0]['code']}/pupils", headers=h).status_code == 200

    def test_classes_are_not_renamed_in_kerf(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        assert c.post("/api/v1/classes", json={"code": "NEW"}, headers=h).json()["source"] == "ums"  # made in UMS (TestTeacherToolsThroughUms)
        assert c.put(f"/api/v1/classes/{code}", json={"label": "x"}, headers=h).json()["code"] == "ums_class"
        assert c.put(f"/api/v1/classes/{code}/pupils/{PUPIL}", json={"displayName": "x"}, headers=h).json()["code"] == "ums_class"
        assert c.delete(f"/api/v1/classes/{code}/pupils/{PUPIL}", headers=h).json()["code"] == "ums_class"

    def test_kerf_settings_still_change(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        r = c.put(f"/api/v1/classes/{code}", json={"requireApproval": False}, headers=h)
        assert r.status_code == 200 and r.json()["requireApproval"] is False
        assert c.put(f"/api/v1/classes/{code}", json={"archived": True}, headers=h).status_code == 200
        assert c.get("/api/v1/classes", headers=h).json() == []
        assert [r["code"] for r in c.get("/api/v1/classes?archived=true", headers=h).json()] == [code]

    def test_new_pupils_are_made_in_ums_and_their_pins_shown_once(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        r = c.post(f"/api/v1/classes/{code}/pupils", json={"pupils": [{"name": "Amal Saleh"}, {"id": "zad1", "name": "Taken Id"}]}, headers=h)
        assert r.status_code == 201, r.text
        out = r.json()
        assert [(p["pupilCode"], p["schoolCode"], p["password"], p["displayName"]) for p in out["created"]] == [("new0", "wfh", "1234", "Amal Saleh")]
        assert out["conflicts"] == ["zad1"]
        assert list(idp.pupils[C1].values())[-1][:2] == ("Amal", "Saleh")
        assert len(c.get(f"/api/v1/classes/{code}/pupils", headers=h).json()) == 2  # the roster was asked again
        assert c.post(f"/api/v1/classes/{code}/pupils", json={"pupilIds": ["x1"]}, headers=h).json()["code"] == "names_needed"

    def test_new_pins_for_cards(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        out = c.post(f"/api/v1/classes/{code}/passwords", json={}, headers=h).json()
        assert out == [{"pupilId": PUPIL, "pupilCode": "zad1", "schoolCode": "wfh", "password": "4821", "displayName": "Zoe Adams"}]
        one = c.post(f"/api/v1/pupils/{PUPIL}/reset-pin", headers=h).json()
        assert one["password"] == "4821" and one["pupilCode"] == "zad1" and one["schoolCode"] == "wfh"

    def test_groups_lists_ums_pupils_by_id_only(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        r = c.get("/api/v1/groups", headers=h)
        assert r.status_code == 200 and r.json()[0]["pupils"] == [PUPIL] and "Zoe" not in r.text

    def test_ums_down_is_a_plain_503(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        c.app_ref.state.rosters._cache.clear()
        real = idp.__class__.__call__

        def down(self, method, url, headers, body):
            if "/v1/classes/" in url:
                from kerf_server.ums import Unreachable
                raise Unreachable("down")
            return real(self, method, url, headers, body)

        idp.__class__.__call__ = down
        try:
            r = c.get(f"/api/v1/classes/{code}/pupils", headers=h)
        finally:
            idp.__class__.__call__ = real
        assert r.status_code == 503 and r.json()["code"] == "ums_unavailable"


class TestPupils:
    def test_pupils_see_activities_of_their_ums_classes(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        a = c.post(f"/api/v1/classes/{code}/activities", json={"title": "Keyring", "published": True}, headers=h)
        assert a.status_code == 201, a.text
        hp = as_(c, idp, PUPIL, PUPIL_CAPS)
        mine = c.get("/api/v1/activities", headers=hp).json()
        assert [x["title"] for x in mine] == ["Keyring"]
        prog = c.get(f"/api/v1/classes/{code}/progress", headers=h).json()
        assert [(p["pupilId"], p.get("displayName")) for p in prog["pupils"]] == [(PUPIL, "Zoe Adams")]
        fb = c.post(f"/api/v1/classes/{code}/activities/{a.json()["id"]}/work/{PUPIL}/feedback", json={"text": "Good"}, headers=h)
        assert fb.status_code in (200, 201), fb.text
        assert c.post(f"/api/v1/classes/{code}/activities/{a.json()["id"]}/work/{PUPIL2}/feedback", json={"text": "x"}, headers=h).status_code == 404

    def test_approval_follows_the_kerf_setting_of_their_classes(self, c, idp):
        from kerf_server.services_classes import groups_of, needs_approval

        as_(c, idp, ADMIN, ADMIN_CAPS)  # opens Kerf for the school
        as_(c, idp, PUPIL, PUPIL_CAPS)
        with c.app_ref.state.db.session() as s:
            assert needs_approval(s, PUPIL)  # Kerf has no row for the class yet: needs approval
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        c.put(f"/api/v1/classes/{code}", json={"requireApproval": False}, headers=h)
        with c.app_ref.state.db.session() as s:
            assert groups_of(s, PUPIL) == [code] and not needs_approval(s, PUPIL)

    def test_pupils_cannot_join_ums_classes_by_code(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        hp = as_(c, idp, PUPIL2, [{"r": "pupil", "school": "s1", "classes": []}])
        assert c.post("/api/v1/groups/join", json={"groupCode": code}, headers=hp).status_code == 404


def test_pupil_card_sign_in_asks_keycloak_for_its_pin_form(c):
    r = c.get("/api/v1/auth/ums/start?app=editor&pupil=pin", follow_redirects=False)
    assert r.status_code == 302 and "pupil_login=pin" in r.headers["location"] and "prompt=login" in r.headers["location"]
    assert "pupil_login" not in c.get("/api/v1/auth/ums/start?app=editor", follow_redirects=False).headers["location"]


def test_dino_import_is_gone(c, idp):
    h = as_(c, idp, TEACHER, TEACHER_CAPS)
    assert c.get("/api/v1/dino/classes", headers=h).status_code in (404, 405)
    assert c.post("/api/v1/dino/classes/import", json={"ids": ["x"]}, headers=h).status_code in (404, 405)


# ---------------------------------------------------------------- kerf-admin ums-classes

GROUP = "11111111-1111-1111-1111-111111111111"
MAP = ("class_id,code,name,group_id\n"
       f"{C1},26-8D-DT,8D Design,{GROUP}\n"
       f"{C2},9B,9B Design,{GROUP}\n"
       f"{C3},26-10C-DT,10C Design,{GROUP}\n"
       "c4444444-0000-0000-0000-000000000004,7A,Other group's class,99999999-9999-9999-9999-999999999999\n")


def world(tmp_path) -> Database:
    cfg = Settings.from_env(data_dir=tmp_path, auth_mode="pins")
    db = Database(cfg.db_url)
    db.create_all()
    seed(db, cfg)
    with db.session() as s:
        s.get(School, "main").ums_group_id = GROUP
        s.add_all([SchoolClass(code="26-8D-DT", school_id="main", source="dino", source_id="26-8D-DT"),
                   SchoolClass(code="9B", school_id="main", require_approval=False, laser=True),
                   SchoolClass(code="LOST", school_id="main")])
        s.flush()
        s.add(Pupil(pupil_id="P1", class_code="9B", pin_hash="x"))
        s.flush()
        s.add_all([GroupMember(class_code="9B", pupil_id="P1"), JoinRequest(school_id="main", class_code="9B", pupil_id="P2")])
        s.add(Activity(id="act-1", class_code="9B", title="Keyring", created_by="st-x"))
    return db


def test_dry_run_changes_nothing(tmp_path):
    db = world(tmp_path)
    lines: list[str] = []
    p = link_classes(db, "main", io.StringIO(MAP), apply=False, out=lines.append)
    assert sorted((code, u.id, how) for code, u, how in p.links) == [("26-8D-DT", C1, "dino-id"), ("9B", C2, "code")]
    assert p.unmatched == ["LOST"]
    assert "Dry run" in lines[0] and "keeps 1 activities" in "\n".join(lines)
    with db.session() as s:
        assert s.get(SchoolClass, "9B").source is None and s.scalars(select(GroupMember)).all()


def test_apply_links_keeps_activities_and_settings_and_is_rerunnable(tmp_path):
    db = world(tmp_path)
    link_classes(db, "main", io.StringIO(MAP), [("LOST", C3)], apply=True, out=lambda _: None)
    with db.session() as s:
        nine = s.get(SchoolClass, "9B")
        assert (nine.source, nine.source_id) == ("ums", C2)
        assert nine.require_approval is False and nine.laser is True and s.get(Activity, "act-1").class_code == "9B"
        assert s.get(SchoolClass, "26-8D-DT").source_id == C1 and s.get(SchoolClass, "LOST").source_id == C3
        assert not s.scalars(select(GroupMember)).all()
        assert s.scalar(select(JoinRequest)).status == "declined"
        ev = s.scalar(select(AuditEvent).where(AuditEvent.subject_id == "26-8D-DT"))
        assert ev.detail["from_source"] == "dino" and ev.detail["from_source_id"] == "26-8D-DT"
    again = link_classes(db, "main", io.StringIO(MAP), apply=True, out=lambda _: None)
    assert not again.links and not again.unmatched and again.done_before == 3


def test_an_empty_row_made_before_the_link_is_replaced_but_a_used_one_is_a_conflict(tmp_path):
    db = world(tmp_path)
    with db.session() as s:
        s.add(SchoolClass(code="AUTO1", school_id="main", source="ums", source_id=C1, require_approval=True))
        s.add(SchoolClass(code="AUTO2", school_id="main", source="ums", source_id=C2, require_approval=True))
        s.flush()
        s.add(Activity(id="act-2", class_code="AUTO2", title="New", created_by=TEACHER))
    p = link_classes(db, "main", io.StringIO(MAP), apply=True, out=lambda _: None)
    assert [code for code, _, _ in p.links] == ["26-8D-DT"] and p.conflicts[0][0] == "9B"
    with db.session() as s:
        assert s.get(SchoolClass, "AUTO1") is None and s.get(SchoolClass, "26-8D-DT").source_id == C1
        assert s.get(SchoolClass, "9B").source is None  # left alone


def test_a_school_not_linked_to_ums_is_refused(tmp_path):
    db = world(tmp_path)
    with db.session() as s:
        s.get(School, "main").ums_group_id = None
    with pytest.raises(SystemExit):
        link_classes(db, "main", io.StringIO(MAP), out=lambda _: None)


class TestCoveredClasses:
    """The school chooses in UMS which classes Kerf covers (`licensed` on GET /v1/me/classes): false = not covered."""

    def test_a_class_not_covered_is_not_listed_or_made(self, c, idp):
        idp.classes[C1]["licensed"] = False
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        assert c.get("/api/v1/classes", headers=h).json() == []
        with c.app_ref.state.db.session() as s:
            assert s.scalar(select(SchoolClass).where(SchoolClass.source_id == C1)) is None

    @pytest.mark.parametrize("licensed", [True, None])
    def test_true_and_not_chosen_both_mean_covered(self, c, idp, licensed):
        idp.classes[C1]["licensed"] = licensed
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        assert [x["label"] for x in c.get("/api/v1/classes", headers=h).json()] == ["8D Design"]

    def test_no_new_activities_but_old_work_stays_readable(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        assert c.post(f"/api/v1/classes/{code}/activities", json={"title": "Keyring", "published": True}, headers=h).status_code == 201
        idp.classes[C1]["licensed"] = False
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        r = c.post(f"/api/v1/classes/{code}/activities", json={"title": "Box"}, headers=h)
        assert r.status_code == 403 and r.json()["code"] == "class_not_covered"
        assert [a["title"] for a in c.get(f"/api/v1/classes/{code}/activities", headers=h).json()] == ["Keyring"]

    def test_a_pupils_classes_leave_out_the_ones_not_covered(self, c, idp):
        from kerf_server.services_umsclasses import session_classes

        as_(c, idp, ADMIN, ADMIN_CAPS)  # opens Kerf for the school
        idp.classes[C1]["licensed"] = False
        as_(c, idp, PUPIL, PUPIL_CAPS)
        with c.app_ref.state.db.session() as s:
            from kerf_server.models import UmsSession

            row = s.scalar(select(UmsSession).where(UmsSession.person_id == PUPIL))
            cls = session_classes(s, row.id)
            assert cls["pupil"] == [] and cls["uncovered"] == [C1]


class TestAgreementState:
    """The school's data agreement from the context token's `data` claim: read_only refuses every write; none keeps pupil features off."""

    def test_read_only_refuses_writes_but_reads_still_work(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        idp.data = "read_only"
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        r = c.put(f"/api/v1/classes/{code}", json={"requireApproval": False}, headers=h)
        assert r.status_code == 403 and r.json()["code"] == "school_read_only" and "read-only" in r.json()["message"]
        r = c.post(f"/api/v1/classes/{code}/activities", json={"title": "Box"}, headers=h)
        assert r.status_code == 403 and r.json()["code"] == "school_read_only"
        assert c.get("/api/v1/classes", headers=h).status_code == 200
        assert c.get(f"/api/v1/classes/{code}/activities", headers=h).status_code == 200
        assert c.put("/api/v1/workspace", json={"tabs": []}, headers=h).status_code != 403
        assert c.post("/api/v1/auth/logout", headers=h).status_code == 204

    def test_pupils_are_held_to_it_too(self, c, idp):
        idp.data = "read_only"
        as_(c, idp, ADMIN, ADMIN_CAPS)
        hp = as_(c, idp, PUPIL, PUPIL_CAPS)
        r = c.post("/api/v1/jobs", json={}, headers=hp)
        assert r.status_code == 403 and r.json()["code"] == "school_read_only"

    def test_none_keeps_pupil_features_off_but_staff_can_set_up(self, c, idp):
        idp.data = "none"
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        assert c.put(f"/api/v1/classes/{code}", json={"requireApproval": False}, headers=h).status_code == 200
        r = c.post(f"/api/v1/classes/{code}/pupils", json={"pupils": [{"name": "New Pupil"}]}, headers=h)
        assert r.status_code == 403 and r.json()["code"] == "school_agreement_required"
        r = c.post(f"/api/v1/classes/{code}/activities", json={"title": "Box"}, headers=h)
        assert r.status_code == 403 and r.json()["code"] == "school_agreement_required"

    def test_other_sign_ins_of_the_school_follow_its_ums_sessions(self, c, idp):
        from kerf_server.security import school_data_state

        idp.data = "read_only"
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        school = c.get("/api/v1/auth/me", headers=h).json()["school"]
        assert school_data_state(c.app_ref.state.db, school) == "read_only"
        assert school_data_state(c.app_ref.state.db, "nowhere") == "active"


class TestTeacherToolsThroughUms:
    def test_make_a_class_in_ums(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        r = c.post("/api/v1/classes", json={"label": "10C Design", "requireApproval": False}, headers=h)
        assert r.status_code == 201, r.text
        doc = r.json()
        assert doc["source"] == "ums" and doc["label"] == "10C Design" and doc["requireApproval"] is False
        assert doc["joinCode"] == "JN4K7" and doc["joinLink"].startswith("https://ums.test/join/")
        made = [k for k, v in idp.classes.items() if v["name"] == "10C Design"][0]
        assert idp.classes[made]["school_asked"] == "s1"  # the teacher's UMS school, from their context token

    def test_class_list_shows_the_ums_join_code_and_link(self, c, idp):
        idp.classes[C1].update(join_code="AB12C", join_link="https://ums.test/join/c1")
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        [cls] = c.get("/api/v1/classes", headers=h).json()
        assert cls["joinCode"] == "AB12C" and cls["joinLink"] == "https://ums.test/join/c1"

    def test_list_and_approve_waiting_joins(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        waiting = c.get(f"/api/v1/classes/{code}/join-requests", headers=h).json()
        assert waiting == [{"id": PUPIL2, "pupilId": PUPIL2, "createdAt": "2026-12-05T09:00:00Z", "status": "pending", "archived": False,
                            "displayName": "Ben Cole"}]  # no email
        r = c.post(f"/api/v1/classes/{code}/join-requests/{PUPIL2}/approve", headers=h)
        assert r.status_code == 200 and r.json()["status"] == "approved"
        assert idp.decided == [(C1, PUPIL2, "approve")]
        assert PUPIL2 in [p["pupilId"] for p in c.get(f"/api/v1/classes/{code}/pupils", headers=h).json()]

    def test_reject_a_join(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        assert c.post(f"/api/v1/classes/{code}/join-requests/{PUPIL2}/decline", headers=h).json()["status"] == "declined"
        assert idp.decided == [(C1, PUPIL2, "reject")]

    def test_temporary_password_shown_once(self, c, idp, caplog):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        r = c.post(f"/api/v1/pupils/{PUPIL}/reset-password", headers=h)
        assert r.status_code == 200 and r.json() == {"pupilId": PUPIL, "temporaryPassword": "river-tiger-42"}
        assert "river-tiger-42" not in caplog.text

    def test_all_refused_before_the_agreement(self, c, idp):
        idp.data = "none"
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        code = code_of(c, h)
        for path in ("/api/v1/classes", f"/api/v1/classes/{code}/join-requests/{PUPIL2}/approve", f"/api/v1/pupils/{PUPIL}/reset-password"):
            r = c.post(path, json={"label": "x"}, headers=h)
            assert r.status_code == 403 and r.json()["code"] == "school_agreement_required", path


class TestNamesOnTheQueue:
    """Staff see pupils' names on the queue and file lists: read live from UMS class rosters, never stored in Kerf."""

    def _queued(self, c, school: str, pupil: str, ticket: int) -> str:
        from kerf_server.models import Job

        with c.app_ref.state.db.session() as s:
            j = Job(id=f"job-{ticket}", pupil_id=pupil, school_id=school, status="approved", preset_id="mdf-3mm", preset_version=1,
                    origin={"mode": "absolute"}, objects=[], ticket=ticket, rank=float(ticket))
            s.add(j)
        return j.id

    def test_the_teacher_sees_their_pupils_names(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        school = c.get("/api/v1/auth/me", headers=h).json()["school"]
        as_(c, idp, PUPIL, PUPIL_CAPS)  # the pupil's own sign-in says which UMS classes they are in
        self._queued(c, school, PUPIL, 1)
        self._queued(c, school, "someone-else", 2)
        r = c.get("/api/v1/queue", headers=h)
        assert r.status_code == 200, r.text
        by = {e["pupilId"]: e.get("pupilName") for e in r.json()}
        assert by == {PUPIL: "Zoe Adams", "someone-else": None}  # a pupil UMS does not show this teacher keeps their ID
        files = c.get("/api/v1/jobs?status=approved", headers=h).json()
        assert {j["pupilId"]: j.get("pupilName") for j in files} == by
        with c.app_ref.state.db.session() as s:
            from kerf_server.models import Person

            assert s.scalars(select(Person)).all() == []  # nothing stored

    def test_a_pupil_who_has_not_signed_in_is_named_from_the_teachers_own_classes(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        school = c.get("/api/v1/auth/me", headers=h).json()["school"]
        self._queued(c, school, PUPIL, 1)
        assert [e.get("pupilName") for e in c.get("/api/v1/queue", headers=h).json()] == ["Zoe Adams"]

    def test_pupils_never_see_names(self, c, idp):
        h = as_(c, idp, TEACHER, TEACHER_CAPS)
        school = c.get("/api/v1/auth/me", headers=h).json()["school"]
        hp = as_(c, idp, PUPIL, PUPIL_CAPS)
        self._queued(c, school, PUPIL, 1)
        self._queued(c, school, PUPIL2, 2)
        r = c.get("/api/v1/queue", headers=hp)
        if r.status_code == 200:
            assert all("pupilName" not in e for e in r.json())
