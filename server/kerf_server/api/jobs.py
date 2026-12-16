"""Jobs: save/submit/approve/cancel, DXF upload as a job, G-code download."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import services_jobs as sj
from .. import services_queue as queue
from .. import services_presets as sp
from ..config import Settings
from ..deps import PAID, get_session, get_settings
from ..errors import ApiError
from ..models import GcodeRow, Job, JobEvent
from ..schemas import validate
from ..security import Principal, require
from ..services_umsclasses import rosters_of
from .dxf import check_options, read_upload, run_cleanup

router = APIRouter(tags=["jobs"])

#: Statuses of files that have left the queue: cut, failed, or cancelled/rejected.
_PROCESSED = {"done", "failed", "cancelled"}


def _receipt(s: Session, j: Job) -> dict[str, Any]:
    """The receipt, with the job's place in the queue while it is waiting there."""
    return sj.receipt(j, queue.position_of(s, j) if j.status == "approved" else None)


@router.get("/jobs")
def list_jobs(
    request: Request,
    status: str | None = Query(None),
    station: str | None = Query(None),
    mine: bool = Query(False),
    limit: int | None = Query(None, ge=1, le=1000),
    who: Principal = Depends(require("pupil", "station")),
    s: Session = Depends(get_session),
):
    wanted = [x.strip() for x in status.split(",") if x.strip()] if status else []
    # Files that have left the queue (the Admin site's Processed files) come most recently processed first, so
    # `limit` keeps the latest ones; everything else comes newest sent first.
    newest = Job.updated_at if wanted and set(wanted) <= _PROCESSED else Job.created_at
    q = select(Job).where(Job.school_id == who.school).order_by(newest.desc(), Job.created_at.desc())
    if mine or not who.staff():
        q = q.where(Job.pupil_id == who.id)
    if wanted:
        q = q.where(Job.status.in_(wanted))
    if station:
        q = q.where((Job.station == station) | Job.station.is_(None))
    jobs = list(s.scalars(q.limit(limit) if limit else q))
    named = queue.staff_names(s, who, rosters_of(request), (j.pupil_id for j in jobs))
    from ..services_classes import groups_by_pupil

    groups = groups_by_pupil(s, who.school, (j.pupil_id for j in jobs)) if who.staff() else None
    return [{**sj.to_doc(j), **({"pupilName": named[j.pupil_id]} if j.pupil_id in named else {}),
             **({"pupilGroups": groups.get(j.pupil_id, [])} if groups is not None else {})} for j in jobs]


@router.post("/jobs", status_code=201)
def create_job(
    doc: dict[str, Any] = Body(...),
    who: Principal = Depends(require("pupil")),
    s: Session = Depends(get_session),
    cfg: Settings = Depends(get_settings),
):
    validate(cfg.shared_dir, "job", doc)
    if doc["status"] not in ("draft", "submitted"):
        raise ApiError(422, "invalid", "A new job can only be saved as 'draft' or 'submitted'.")
    if doc["status"] == "submitted":
        from ..services_schools import require_paid

        require_paid(s, who.school)  # sending for cutting is the paid service; saving a draft is free
    j = sj.create(s, cfg, who, doc, status=doc["status"])
    return _receipt(s, j)


@router.post("/jobs/from-dxf", status_code=201)
async def job_from_dxf(
    file: UploadFile = File(...),
    presetId: str = Form(...),
    pupilId: str | None = Form(None),
    toleranceMm: float = Form(0.01),
    unitsOverride: str | None = Form(None),
    submit: bool = Form(False),
    who: Principal = Depends(require("pupil")),
    s: Session = Depends(get_session),
    cfg: Settings = Depends(get_settings),
):
    check_options(toleranceMm, unitsOverride)
    if pupilId and pupilId != who.id and not who.is_teacher:
        raise ApiError(403, "forbidden", "You can only save files under your own pupil ID.")
    owner = (pupilId or who.id) if who.is_teacher else who.id
    out = await run_cleanup(await read_upload(file, cfg), toleranceMm, unitsOverride)
    doc = {"pupilId": owner, "preset": {"id": presetId}, "origin": {"mode": "current-position", "anchor": "bottom-left"}, "objects": out.objects}
    j = sj.create(s, cfg, who, doc, source="dxf", report=out.report, units=out.units, status="submitted" if submit else "draft")
    return {**_receipt(s, j), "report": out.report, "units": out.units}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, who: Principal = Depends(require("pupil", "station")), s: Session = Depends(get_session)):
    return sj.to_doc(sj.get_visible(s, job_id, who))


@router.get("/jobs/{job_id}/events")
def job_events(job_id: str, who: Principal = Depends(require("pupil", "station")), s: Session = Depends(get_session)):
    sj.get_visible(s, job_id, who)
    rows = s.scalars(select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id))
    return [{"ts": e.ts.isoformat(), "actor": e.actor, "kind": e.kind, "detail": e.detail} for e in rows]


@router.put("/jobs/{job_id}")
def replace_job(
    job_id: str,
    doc: dict[str, Any] = Body(...),
    who: Principal = Depends(require("pupil")),
    s: Session = Depends(get_session),
    cfg: Settings = Depends(get_settings),
):
    validate(cfg.shared_dir, "job", doc)
    j = sj.get_owned(s, job_id, who)
    return sj.receipt(sj.replace(s, who, j, doc))


@router.post("/jobs/{job_id}/submit", dependencies=PAID)
def submit_job(job_id: str, body: dict[str, Any] | None = Body(None), who: Principal = Depends(require("pupil")), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)):
    accepted = isinstance(body, dict) and body.get("acceptOpenPaths") is True  # the pupil was warned about open Cut paths and chose to send anyway
    j = sj.submit(s, cfg, who, sj.get_owned(s, job_id, who), accepted)
    s.flush()
    return _receipt(s, j)


@router.post("/jobs/{job_id}/approve", dependencies=PAID)
def approve_job(job_id: str, body: dict[str, Any] | None = Body(None), who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    j = sj.get_visible(s, job_id, who)
    sj.approve(s, who, j, (body or {}).get("station"))
    s.flush()
    return _receipt(s, j)


@router.put("/jobs/{job_id}/preset", dependencies=PAID)
def change_preset(job_id: str, body: dict[str, Any] = Body(...), who: Principal = Depends(require("teacher", "technician")), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)):
    """Change a waiting file's material (Queue page). It keeps its place in the queue."""
    pid = body.get("presetId")
    if not isinstance(pid, str) or not pid:
        raise ApiError(422, "invalid", "Send presetId: the material to use.")
    j = sj.change_preset(s, cfg, who, sj.get_visible(s, job_id, who), pid)
    s.flush()
    return _receipt(s, j)


@router.put("/jobs/{job_id}/objects", dependencies=PAID)
def change_design(job_id: str, body: dict[str, Any] = Body(...), who: Principal = Depends(require("teacher", "technician")), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)):
    """Fix a waiting file's shapes (Station page: duplicate lines removed). It keeps its place in the queue."""
    j = sj.change_design(s, cfg, who, sj.get_visible(s, job_id, who), body.get("objects"))
    s.flush()
    return _receipt(s, j)


@router.post("/jobs/{job_id}/requeue", dependencies=PAID)
def requeue_job(job_id: str, who: Principal = Depends(require("teacher")), s: Session = Depends(get_session)):
    """Put a processed file (cut, failed, cancelled or rejected) back at the end of the queue."""
    j = sj.requeue(s, who, sj.get_visible(s, job_id, who))
    s.flush()
    return _receipt(s, j)


@router.post("/jobs/{job_id}/reject", dependencies=PAID)
def reject_job(job_id: str, body: dict[str, Any] = Body(...), who: Principal = Depends(require("teacher", "technician")), s: Session = Depends(get_session)):
    reason = body.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise ApiError(422, "invalid", "Give a reason so the pupil knows what to fix.")
    return sj.receipt(sj.reject(s, who, sj.get_visible(s, job_id, who), reason))


@router.post("/jobs/{job_id}/defer", dependencies=PAID)
def defer_job(job_id: str, who: Principal = Depends(require("pupil", "station")), s: Session = Depends(get_session)):
    j = sj.get_visible(s, job_id, who)  # a pupil can only defer their own
    queue.defer(s, who, j)
    return _receipt(s, j)


@router.get("/queue", dependencies=PAID)
def get_queue(request: Request, station: str | None = Query(None), who: Principal = Depends(require("pupil", "station")), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)):
    return queue.entries(s, who, cfg, station, rosters_of(request))


@router.post("/queue/{job_id}/move", dependencies=PAID)
def move_in_queue(job_id: str, body: dict[str, Any] = Body(...), who: Principal = Depends(require("teacher")), s: Session = Depends(get_session), cfg: Settings = Depends(get_settings)):
    j = sj.get_visible(s, job_id, who)
    pos = body.get("position")
    if pos is not None and (not isinstance(pos, int) or isinstance(pos, bool) or pos < 1):
        raise ApiError(422, "invalid", "'position' must be a whole number from 1.")
    queue.move(s, who, j, body.get("to"), pos)
    s.flush()
    return queue.entries(s, who, cfg)


@router.put("/jobs/{job_id}/name")
def rename_job(job_id: str, body: dict[str, Any] = Body(...), who: Principal = Depends(require("pupil")), s: Session = Depends(get_session)):
    if "name" not in body or not (body["name"] is None or isinstance(body["name"], str)):
        raise ApiError(422, "invalid", "name is text (or null to clear it).")
    j = sj.rename(s, who, sj.get_owned(s, job_id, who), body["name"])
    return {"id": j.id, "name": j.name}


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, who: Principal = Depends(require("pupil")), s: Session = Depends(get_session)):
    sj.delete(s, who, sj.get_owned(s, job_id, who))


@router.post("/jobs/{job_id}/cancel", dependencies=PAID)
def cancel_job(job_id: str, who: Principal = Depends(require("pupil")), s: Session = Depends(get_session)):
    return sj.receipt(sj.cancel(s, who, sj.get_owned(s, job_id, who)))


@router.get("/jobs/{job_id}/gcode", response_class=PlainTextResponse, dependencies=PAID)
def job_gcode(job_id: str, station: str | None = Query(None), who: Principal = Depends(require("pupil", "station")), s: Session = Depends(get_session)):
    j = sj.get_visible(s, job_id, who)
    row = s.scalar(select(GcodeRow).where(GcodeRow.job_id == j.id, GcodeRow.station == (station or "")))
    if row is None:
        raise ApiError(404, "not_found", "No G-code has been made for that yet.")
    return PlainTextResponse(row.text, headers={"X-Gcode-Sha256": row.sha256})
