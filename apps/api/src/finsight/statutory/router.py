"""HTTP routes: statutory rule register (FR-STAT-07, read-only)."""

from fastapi import APIRouter

from finsight.core.http import DB
from finsight.security.deps import protected
from finsight.statutory import service

router = APIRouter(dependencies=protected)


@router.get("/statutory/rules")
def rules(db: DB):
    return service.register(db)
