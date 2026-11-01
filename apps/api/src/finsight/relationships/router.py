"""HTTP routes: relationship suggestions and the Unmatched Money Review."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter

from finsight.core.http import DB, In
from finsight.relationships import service
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


@router.get("/matching/suggestions")
def suggestions(db: DB, status: Literal["suggested", "confirmed", "rejected"] = "suggested", refresh: bool = True):
    if refresh and status == "suggested":
        service.suggest(db)
    return service.list_groups(db, status)


@router.post("/matching/suggestions/run")
def run(db: DB):
    return {"suggestions": [service.group_out(db, g) for g in service.suggest(db)]}


class ConfirmIn(In):
    date: dt.date | None = None


@router.post("/matching/suggestions/{gid}/confirm")
def confirm(gid: uuid.UUID, db: DB, body: ConfirmIn | None = None):
    return service.confirm(db, gid, on=body.date if body else None)


@router.post("/matching/suggestions/{gid}/reject")
def reject(gid: uuid.UUID, db: DB):
    return service.group_out(db, service.reject(db, gid))


@router.get("/matching/unmatched")
def unmatched(db: DB):
    service.suggest(db)
    return service.unmatched(db)


@router.get("/matching/config")
def get_config(db: DB):
    return service.config(db)


@router.put("/matching/config")
def put_config(body: dict, db: DB):
    return service.set_config(db, body)


@router.get("/matching/payday-suggestion")
def payday(db: DB):
    return service.payday_suggestion(db)
