"""The identities linked to each person (which sign-in, which subject, which school).

Everyone signs in through the school account service (dino-ums); DINO's own sign-in stays only while a server has KERF_DINO_SIGNIN
on. Kerf has no per-school sign-in methods any more (the `schools.sign_in` column is left unused until the copies are dropped).
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from .db import utcnow
from .models import Identity


def remember(s: Session, provider: str, subject: str, person_id: str, school_id: str) -> Identity:
    """Link a sign-in to a person (first time), or note that it was used again."""
    row = s.get(Identity, (provider, subject))
    if row is None:
        row = Identity(provider=provider, subject=subject, person_id=person_id, school_id=school_id)
        s.add(row)
    row.last_seen = utcnow()
    return row
