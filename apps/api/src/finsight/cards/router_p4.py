"""HTTP routes: card minimum/payable fields, BNM card rules, utilisation, credit float and cash reserves (Phase 4).

Included before the Phase 1 card router so fixed paths such as /cards/overview win over /cards/{card_id}."""

import datetime as dt
import uuid

from fastapi import APIRouter

from finsight.accounts import service as accounts
from finsight.cards import credit_float, minimum
from finsight.core.clock import today
from finsight.core.errors import Unprocessable
from finsight.core.http import DB, In
from finsight.core.money import Money
from finsight.security.deps import protected
from finsight.statutory.service import register

router = APIRouter(dependencies=protected)


@router.get("/cards/overview")
def overview(db: DB):
    return minimum.utilisation_overview(db, today())


@router.get("/cards/credit-float")
def float_analysis(db: DB):
    return credit_float.credit_float(db, today())


@router.get("/cards/rules")
def card_rules(db: DB):
    """FR-CC-11: the card rules from the effective-dated register, with source and review date."""
    return [r for r in register(db) if r["code"].startswith("card.")]


class LateChargeIn(In):
    charge: Money
    outstanding: Money
    on: dt.date | None = None


@router.post("/cards/late-charge-check")
def late_charge_check(body: LateChargeIn, db: DB):
    return minimum.late_charge_check(db, body.charge, body.outstanding, body.on or today())


class ReserveIn(In):
    card_id: uuid.UUID
    amount: Money
    from_account_id: uuid.UUID | None = None
    date: dt.date | None = None
    note: str | None = None


@router.get("/cards/reserves")
def reserves(db: DB, card_id: uuid.UUID | None = None):
    return credit_float.list_reserves(db, card_id)


@router.post("/cards/reserves", status_code=201)
def add_reserve(body: ReserveIn, db: DB):
    r = credit_float.add_reserve(
        db,
        card_id=body.card_id,
        amount=body.amount,
        on=body.date or today(),
        from_account_id=body.from_account_id,
        note=body.note,
    )
    return {"id": str(r.id), "float": credit_float.credit_float(db, today())}


@router.post("/cards/reserves/{reserve_id}/release")
def release_reserve(reserve_id: uuid.UUID, db: DB):
    credit_float.release_reserve(db, reserve_id, today())
    return credit_float.credit_float(db, today())


@router.get("/cards/{card_id}/payable")
def payable(card_id: uuid.UUID, db: DB):
    card = accounts.get_account(db, card_id)
    if card.kind != "credit_card":
        raise Unprocessable("not_card", "Choose a credit card.")
    return minimum.payable_fields(db, card, today())


@router.post("/cards/{card_id}/minimum-estimate", status_code=201)
def keep_estimate(card_id: uuid.UUID, db: DB):
    card = accounts.get_account(db, card_id)
    if card.kind != "credit_card":
        raise Unprocessable("not_card", "Choose a credit card.")
    row = minimum.snapshot_estimate(db, card, today())
    if row is None:
        raise Unprocessable(
            "estimate_unavailable", "Set the card's statement day and make sure the BNM rule is loaded first."
        )
    return minimum.payable_fields(db, card, today())
