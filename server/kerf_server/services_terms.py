"""A school's plan: which parts of Kerf it has and its limits. Plans are UMS's (docs/AUTH-UMS.md): Kerf keeps no plans, terms,
trials or billing of its own.

A UMS school's plan comes from `GET /v1/groups/{grp}/entitlements?app=kerf-sabre`, read at each sign-in and whenever the token's
`ent` changes, and is **held in memory only** (`UMS_PLANS`, by group id). A paid tier has everything with no limits unless its
`features` say otherwise; a free tier has the free tools (`FREE`) unless its `features` say otherwise. `features` may name Kerf's
features (laser, activities: true/false) and limits (a whole number, or null for no limit); anything else is ignored.

A school whose plan is not known yet (the server restarted and nobody of that school has signed in since; `FETCH` could not read it
through a signed-in person's session either) and a school not linked to UMS (development servers only) have everything: a restart
must never stop a paid school's lasers.

`laserGroups` limits how many groups may send files to the laser (the school admin picks them, `SchoolClass.laser`); null: every
group may.
"""
from __future__ import annotations

import copy
import logging
from typing import Any, Callable

from sqlalchemy.orm import Session

from .errors import ApiError
from .models import School

log = logging.getLogger("kerf.terms")

FEATURES = ("laser", "activities")
LIMITS = ("groupsPerSchool", "pupilsPerGroup", "filesPerPupil", "laserGroups")
FEATURE_TEXT = {"laser": "sending files to the laser (the queue, approval, Station pages, the camera)", "activities": "activities and teacher feedback"}
LIMIT_TEXT = {"filesPerPupil": "files per pupil", "groupsPerSchool": "groups in a school", "pupilsPerGroup": "pupils in a group", "laserGroups": "groups that send to the laser"}
#: A free tier whose entitlements name no features: the free tools.
FREE: dict[str, Any] = {"features": {"laser": False, "activities": False},
                        "limits": {"groupsPerSchool": 20, "pupilsPerGroup": 50, "filesPerPupil": 20, "laserGroups": None}}
EVERYTHING: dict[str, Any] = {"features": {f: True for f in FEATURES}, "limits": {k: None for k in LIMITS}}

#: group_id -> {tier, features, limits}, from UMS. Memory only: never written to the database.
UMS_PLANS: dict[str, dict[str, Any]] = {}
#: Set at start-up (services_ums.plan_fetcher): reads a group's entitlements through one of its signed-in people's sessions, or None.
FETCH: Callable[[str], Any] | None = None


def hold_ums_plan(group_id: str, doc: Any) -> str | None:
    """Keep an entitlements answer for this group in memory and return its tier (free, paid, or None when UMS did not say)."""
    if not isinstance(doc, dict):
        return None
    sub = doc.get("subscription")
    tier = "free" if sub is None else (sub.get("tier") if isinstance(sub, dict) and sub.get("tier") in ("free", "paid") else None)
    raw = doc.get("features") if isinstance(doc.get("features"), dict) else {}
    feats = {k: bool(raw[k]) for k in FEATURES if k in raw}
    lims = {k: raw[k] for k in LIMITS if k in raw and (raw[k] is None or (isinstance(raw[k], int) and not isinstance(raw[k], bool) and raw[k] >= 0))}
    if tier is not None:
        UMS_PLANS[group_id] = {"tier": tier, "features": feats, "limits": lims}
    return tier


def _plan(row: School | None) -> dict[str, Any] | None:
    if row is None or not row.ums_group_id:
        return None
    got = UMS_PLANS.get(row.ums_group_id)
    if got is None and FETCH is not None:
        try:
            hold_ums_plan(row.ums_group_id, FETCH(row.ums_group_id))
        except Exception as e:  # noqa: BLE001 - UMS being away must not stop the school
            log.info("could not read school=%s plan from UMS: %s", row.id, type(e).__name__)
        got = UMS_PLANS.get(row.ums_group_id)
    return got


def plan_name(row: School | None) -> str:
    """free or paid (paid while the plan is unknown, see the module doc)."""
    p = _plan(row)
    return "paid" if p is None else p["tier"]


def effective(row: School | None) -> dict[str, Any]:
    """What the school has right now: `{features, limits, paid}`."""
    p = _plan(row)
    if p is None:
        return {**copy.deepcopy(EVERYTHING), "paid": True}
    paid = p["tier"] == "paid"
    base = EVERYTHING if paid else FREE
    return {"features": {k: bool(p["features"].get(k, base["features"][k])) for k in FEATURES},
            "limits": {k: p["limits"].get(k, base["limits"][k]) for k in LIMITS}, "paid": paid}


def of(s: Session, school_id: str | None) -> dict[str, Any]:
    return effective(s.get(School, school_id) if school_id else None)


def has(s: Session, school_id: str | None, feature: str) -> bool:
    return bool(of(s, school_id)["features"].get(feature))


def require(s: Session, school_id: str | None, feature: str) -> None:
    if not has(s, school_id, feature):
        raise ApiError(403, "paid_feature", f"Your school's plan does not include {FEATURE_TEXT[feature]}. Your school's admin can change the plan in the school account.")


def limit(s: Session, school_id: str | None, key: str) -> int | None:
    return of(s, school_id)["limits"].get(key)


def check_limit(s: Session, school_id: str | None, key: str, current: int, adding: int = 1) -> None:
    """409 `limit_reached` when the school would go over one of its limits."""
    cap = limit(s, school_id, key)
    if cap is None or current + adding <= cap:
        return
    raise ApiError(409, "limit_reached", f"Your school's plan allows up to {cap} {LIMIT_TEXT[key]}"
                   + (f" (this would make {current + adding})." if adding > 1 else "."), [{"limit": key, "max": cap, "current": current}])
