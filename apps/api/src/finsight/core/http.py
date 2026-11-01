"""Shared HTTP helpers for the module routers: request base model, DB dependency, idempotency."""

import hashlib
import json
import uuid
from typing import Annotated

from fastapi import Depends
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.orm import Session

from finsight.core.db import get_db
from finsight.core.errors import Conflict, Unprocessable
from finsight.transactions.models import IdempotencyRecord

# scope="function": the request's transaction is committed BEFORE the response is sent (D-15). FastAPI's default
# ("request") runs the commit after the response, so a client re-fetching immediately could read stale or
# half-committed data, and a commit failure would follow a 200.
DB = Annotated[Session, Depends(get_db, scope="function")]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _enc(x):
    return jsonable_encoder(x, custom_encoder={})


def idempotent(db: Session, key: str | None, body: dict, fn):
    if not key:
        return fn()
    try:
        k = uuid.UUID(key)
    except ValueError:
        raise Unprocessable("idempotency_key_invalid", "Idempotency-Key must be a UUID.") from None
    h = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": str(k)})  # same key: one at a time
    rec = db.get(IdempotencyRecord, k)
    if rec:
        if rec.request_hash != h:
            raise Conflict("idempotency_key_reused", "This request key was already used for a different request.")
        return JSONResponse(rec.response, status_code=rec.status_code)
    out = _enc(fn())
    db.add(IdempotencyRecord(key=k, request_hash=h, response=out, status_code=201))
    return JSONResponse(out, status_code=201)
