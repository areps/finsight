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


# ================================================================== Phase 5c — Ask Your Money
from fastapi import File, Form, UploadFile  # noqa: E402

from finsight.assistant import ask  # noqa: E402


class AskSessionIn(In):
    mode: str = "ask"


@router.post("/assistant/ask/sessions", status_code=201)
def new_ask_session(db: DB):
    return ask.ask_out(db, service.new_session(db, "ask"))


@router.get("/assistant/ask/sessions/{sid}")
def get_ask_session(sid: uuid.UUID, db: DB):
    return ask.ask_out(db, ask._session(db, sid))


class AskIn(In):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/assistant/ask/sessions/{sid}/messages")
def ask_question(sid: uuid.UUID, body: AskIn, db: DB):
    ask.ask(db, sid, body.text)
    return ask.ask_out(db, ask._session(db, sid))


class ConsentIn(In):
    scopes: list[str]
    descriptions: bool = False


@router.put("/assistant/ask/sessions/{sid}/consent")
def records_consent(sid: uuid.UUID, body: ConsentIn, db: DB):
    return ask.ask_out(db, ask.set_records_consent(db, sid, body.scopes, body.descriptions))


@router.delete("/assistant/ask/sessions/{sid}/consent")
def revoke_consent(sid: uuid.UUID, db: DB):
    return ask.ask_out(db, ask.revoke_records_consent(db, sid))


@router.post("/assistant/ask/sessions/{sid}/attachments", status_code=201)
async def add_attachment(sid: uuid.UUID, db: DB, file: UploadFile = File(...), password: str | None = Form(None)):
    data = await file.read()
    a = ask.attach(db, sid, data=data, filename=file.filename or "attachment", password=password or None)
    return ask.attachment_out(a)


class AttachmentConsentIn(In):
    figures: bool = False
    content: bool = False


@router.put("/assistant/attachments/{aid}/consent")
def attachment_consent(aid: uuid.UUID, body: AttachmentConsentIn, db: DB):
    return ask.attachment_out(ask.set_attachment_consent(db, aid, figures=body.figures, content=body.content))


@router.delete("/assistant/attachments/{aid}", status_code=204)
def remove_attachment(aid: uuid.UUID, db: DB):
    ask.delete_attachment(db, aid)


class ImportIn(In):
    password: str | None = Field(None, max_length=200)


@router.post("/assistant/attachments/{aid}/import")
def import_attachment(aid: uuid.UUID, body: ImportIn, db: DB):
    return ask.attachment_out(ask.import_attachment(db, aid, body.password))
