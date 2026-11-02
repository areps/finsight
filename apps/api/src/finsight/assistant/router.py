"""CR-009 assistant routes. Session + CSRF like every other module (`protected`)."""

import uuid

from fastapi import APIRouter, Header
from pydantic import Field

from finsight.assistant import service
from finsight.core.http import DB, In, idempotent
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


@router.get("/assistant/sessions")
def list_sessions(db: DB):
    return service.sessions(db)


@router.post("/assistant/sessions", status_code=201)
def new_session(db: DB):
    return service.session_out(db, service.new_session(db))


@router.get("/assistant/sessions/{sid}")
def get_session(sid: uuid.UUID, db: DB):
    return service.session_out(db, service.get_session(db, sid))


@router.delete("/assistant/sessions/{sid}", status_code=204)
def delete_session(sid: uuid.UUID, db: DB):
    service.delete_session(db, sid)


class MessageIn(In):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/assistant/sessions/{sid}/messages")
def send(sid: uuid.UUID, body: MessageIn, db: DB):
    return service.session_out(db, service.send(db, sid, body.text))


@router.post("/assistant/sessions/{sid}/confirm-all")
def confirm_all(sid: uuid.UUID, db: DB):
    out = service.confirm_all(db, sid)
    return {**out, "session": service.session_out(db, service.get_session(db, sid))}


class EditIn(In):
    changes: dict


@router.patch("/assistant/proposals/{pid}")
def edit(pid: uuid.UUID, body: EditIn, db: DB):
    return service.proposal_out(db, service.edit(db, pid, body.changes))


@router.post("/assistant/proposals/{pid}/confirm")
def confirm(pid: uuid.UUID, db: DB, idempotency_key: str | None = Header(None)):
    return idempotent(
        db, idempotency_key, {"confirm": str(pid)}, lambda: service.proposal_out(db, service.confirm(db, pid))
    )


@router.post("/assistant/proposals/{pid}/discard")
def discard(pid: uuid.UUID, db: DB):
    return service.proposal_out(db, service.discard(db, pid))
