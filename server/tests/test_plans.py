"""Free and paid schools: the plan is UMS's (entitlements, held in memory). A free school has the free tools only; the paid service
answers 403 paid_feature. Only Kerf's site admins see all schools; nobody sets plans in Kerf."""
from __future__ import annotations

import pytest

from kerf_server.security import issue_token

from .conftest import auth
from .test_jobs import job_doc

API = "/api/v1"
GROUP = "22222222-2222-2222-2222-222222222222"


@pytest.fixture()
def free(client, app):
    db = app.state.db
    root = auth(issue_token(db, "platform", "root"))
    from kerf_server.services_terms import hold_ums_plan

    hold_ums_plan(GROUP, {"subscription": {"tier": "free"}})  # what UMS said at a sign-in
    r = client.post(f"{API}/schools", json={"id": "westfield-high", "umsGroupId": GROUP}, headers=root)
    assert r.status_code == 201 and r.json()["plan"] == "free"
    t = {r_: auth(issue_token(db, r_, f"{r_}-wf", school="westfield-high")) for r_ in ("pupil", "teacher", "admin", "station")}
    return {"root": root, "doc": r.json(), **t}


@pytest.fixture()
def free_dev(client, app, monkeypatch):
    """A free school whose groups are Kerf's own (development mode, not linked to UMS), for the group limits."""
    db = app.state.db
    root = auth(issue_token(db, "platform", "root"))
    assert client.post(f"{API}/schools", json={"id": "westfield-high"}, headers=root).status_code == 201
    from kerf_server import services_terms

    real = services_terms._plan
    monkeypatch.setattr(services_terms, "_plan", lambda row: {"tier": "free", "features": {}, "limits": {}}
                        if row is not None and row.id == "westfield-high" else real(row))
    t = {r_: auth(issue_token(db, r_, f"{r_}-wf", school="westfield-high")) for r_ in ("pupil", "teacher", "admin", "station")}
    return {"root": root, **t}


class TestPlanFromUms:
    def test_a_school_not_in_ums_has_everything_and_ums_features_win(self, client, tokens, free):
        from kerf_server.services_terms import hold_ums_plan

        assert client.get(f"{API}/school", headers=auth(tokens["teacher"])).json()["plan"] == "paid"  # a development school
        hold_ums_plan(GROUP, {"subscription": {"tier": "free"}, "features": {"activities": True}})
        assert client.get(f"{API}/school/terms", headers=free["teacher"]).json()["features"] == {"laser": False, "activities": True}


class TestFreeSchool:
    def test_the_free_tools_work(self, client, free):
        assert client.post(f"{API}/jobs", json=job_doc(pupil="pupil-wf"), headers=free["pupil"]).status_code == 201  # save a draft
        assert client.get(f"{API}/presets", headers=free["pupil"]).status_code == 200
        assert client.get(f"{API}/jobs", headers=free["teacher"]).status_code == 200

    def test_a_free_development_school_can_make_groups(self, client, free_dev):
        assert client.post(f"{API}/classes", json={"code": "WF7"}, headers=free_dev["teacher"]).status_code == 201

    @pytest.mark.parametrize("method,path,who", [
        ("get", "/queue", "pupil"), ("get", "/stations", "teacher"), ("get", "/cutter/kinds", "admin"),
        ("get", "/classes/WF7/activities", "teacher"), ("get", "/activities", "pupil"),
    ])
    def test_the_paid_service_is_refused(self, client, free, method, path, who):
        r = getattr(client, method)(f"{API}{path}", headers=free[who])
        assert r.status_code == 403 and r.json()["code"] == "paid_feature", (path, r.text)

    def test_sending_for_cutting_is_refused_but_the_draft_is_kept(self, client, free):
        assert client.post(f"{API}/jobs", json=job_doc(pupil="pupil-wf", status="submitted"), headers=free["pupil"]).json()["code"] == "paid_feature"
        jid = client.post(f"{API}/jobs", json=job_doc(pupil="pupil-wf"), headers=free["pupil"]).json()["id"]
        r = client.post(f"{API}/jobs/{jid}/submit", headers=free["pupil"])
        assert r.status_code == 403 and r.json()["code"] == "paid_feature"

    def test_a_laser_cannot_connect(self, client, free, tokens):
        import copy
        from starlette.websockets import WebSocketDisconnect
        m = copy.deepcopy(client.get(f"{API}/machines/station-1", headers=auth(tokens["teacher"])).json())
        m["id"] = "station-wf"
        assert client.put(f"{API}/machines/station-wf", json=m, headers=free["admin"]).status_code == 200
        with pytest.raises(WebSocketDisconnect) as e:
            with client.websocket_connect(f"{API}/ws/cutter", headers=free["station"]) as ws:
                ws.receive_json()
        assert e.value.code == 4402


class TestPlatform:
    def test_the_plan_follows_ums_and_kerf_cannot_set_it(self, client, free):
        from kerf_server.services_terms import hold_ums_plan

        hold_ums_plan(GROUP, {"subscription": {"tier": "paid"}})
        assert client.get(f"{API}/queue", headers=free["pupil"]).status_code == 200
        assert client.patch(f"{API}/schools/westfield-high", json={"plan": "free"}, headers=free["root"]).status_code in (404, 405)

    def test_school_admins_are_not_site_admins(self, client, free, tokens):
        for who in (free["admin"], auth(tokens["teacher"])):
            assert client.get(f"{API}/schools", headers=who).status_code == 403
        assert any(s["id"] == "westfield-high" and s["umsGroupId"] == GROUP for s in client.get(f"{API}/schools", headers=free["root"]).json())
