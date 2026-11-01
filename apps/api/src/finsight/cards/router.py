"""HTTP routes: Credit cards: statement cycles, components, planned payments."""

import datetime as dt
import uuid

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts import service as accounts
from finsight.accounts.models import FinancialAccount
from finsight.cards import service as cards
from finsight.core.clock import today
from finsight.core.errors import NotFound
from finsight.core.http import DB, In
from finsight.core.money import Money
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


# ====================================================================== cards
@router.get("/cards")
def list_cards(db: DB):
    return [
        cards.card_view(db, fa, today())
        for fa in db.scalars(
            select(FinancialAccount).where(FinancialAccount.kind == "credit_card", FinancialAccount.archived.is_(False))
        )
    ]


@router.get("/cards/{card_id}")
def get_card(card_id: uuid.UUID, db: DB):
    return cards.card_view(db, accounts.get_account(db, card_id), today())


class CycleIn(In):
    statement_date: dt.date
    due_date: dt.date
    statement_balance: Money
    minimum_due: Money
    previous_balance: Money | None = None


@router.post("/cards/{card_id}/cycles", status_code=201)
def create_cycle(card_id: uuid.UUID, body: CycleIn, db: DB):
    c = cards.create_cycle(db, card_id, **body.model_dump())
    return cards.cycle_status(db, c, today())


class CyclePatch(In):
    statement_date: dt.date | None = None
    due_date: dt.date | None = None
    statement_balance: Money | None = None
    minimum_due: Money | None = None
    previous_balance: Money | None = None
    verified: bool | None = None
    reason: str | None = None


def _cycle_of(db: Session, card_id: uuid.UUID, cycle_id: uuid.UUID):
    """The statement must belong to the card in the URL (code review CR-F19)."""
    from finsight.cards.models import CardCycle

    c = db.get(CardCycle, cycle_id)
    if c is None or c.card_account_id != card_id:
        raise NotFound("cycle_not_found", "That statement doesn't exist for this card.")
    return c


@router.patch("/cards/{card_id}/cycles/{cycle_id}")
def patch_cycle(card_id: uuid.UUID, cycle_id: uuid.UUID, body: CyclePatch, db: DB):
    _cycle_of(db, card_id, cycle_id)
    changes = body.model_dump(exclude={"reason"})
    c = cards.update_cycle(db, cycle_id, changes, body.reason)
    return cards.cycle_status(db, c, today())


@router.put("/cards/{card_id}/cycles/{cycle_id}/components")
def put_components(card_id: uuid.UUID, cycle_id: uuid.UUID, body: dict[str, Money], db: DB):
    c = _cycle_of(db, card_id, cycle_id)
    cards.set_components(db, cycle_id, body)
    return cards.cycle_status(db, c, today())


class IssuerIn(In):
    amount: Money
    as_of: dt.date


@router.post("/cards/{card_id}/issuer-outstanding", status_code=201)
def issuer_outstanding(card_id: uuid.UUID, body: IssuerIn, db: DB):
    accounts.add_reported_figure(
        db, kind="current_outstanding", amount=body.amount, as_of=body.as_of, account_id=card_id
    )
    return cards.card_view(db, accounts.get_account(db, card_id), today())


class PlannedIn(In):
    amount: Money
    planned_date: dt.date
    from_account_id: uuid.UUID | None = None


@router.post("/cards/{card_id}/cycles/{cycle_id}/planned-payments", status_code=201)
def add_planned(card_id: uuid.UUID, cycle_id: uuid.UUID, body: PlannedIn, db: DB):
    _cycle_of(db, card_id, cycle_id)
    cards.add_planned(db, cycle_id, **body.model_dump())
    return cards.card_view(db, accounts.get_account(db, card_id), today())


@router.delete("/cards/{card_id}/planned-payments/{planned_id}")
def delete_planned(card_id: uuid.UUID, planned_id: uuid.UUID, db: DB):
    cards.cancel_planned(db, planned_id)
    return cards.card_view(db, accounts.get_account(db, card_id), today())
