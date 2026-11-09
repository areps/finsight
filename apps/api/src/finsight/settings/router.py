"""HTTP routes: Settings, onboarding and reference data."""

from typing import Literal

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount, Institution
from finsight.core.http import DB, In
from finsight.income.models import IncomeSource
from finsight.ledger.chart import SPENDING_CATEGORIES
from finsight.ledger.models import LedgerAccount
from finsight.security.deps import protected
from finsight.settings import service as settings

router = APIRouter(dependencies=protected)


# ====================================================================== settings & onboarding
@router.get("/settings")
def get_settings_(db: DB):
    return settings.all_settings(db)


@router.patch("/settings")
def patch_settings_(body: dict, db: DB):
    return settings.patch_settings(db, body)


# CR-010: AI endpoint, model discovery and connection test (the key never leaves the server)
@router.get("/settings/ai")
def ai_info(db: DB):
    from finsight.settings import ai_provider

    return ai_provider.info(db)


@router.get("/settings/ai/models")
def ai_models(db: DB):
    from finsight.settings import ai_provider

    return {"endpoint": ai_provider.host(), "models": ai_provider.discover(db)}


class AiTest(In):
    model: str | None = None


@router.post("/settings/ai/test")
def ai_test(body: AiTest, db: DB):
    from finsight.settings import ai_provider

    return ai_provider.test_connection(db, body.model)


@router.get("/onboarding")
def get_onboarding(db: DB):
    return {"steps": settings.onboarding(db), "completeness": completeness(db)}


class OnbIn(In):
    status: Literal["pending", "done", "skipped"]


@router.put("/onboarding/{step}")
def put_onboarding(step: str, body: OnbIn, db: DB):
    return {"steps": settings.set_onboarding(db, step, body.status)}


def completeness(db: Session) -> list[dict]:
    kinds = {k for (k,) in db.execute(select(FinancialAccount.kind).where(FinancialAccount.archived.is_(False)))}
    out = []
    if not kinds & {"bank", "ewallet", "cash"}:
        out.append(
            {
                "key": "no_cash_accounts",
                "message": "Add your bank or eWallet accounts to see your real money.",
                "action": "/accounts/new",
            }
        )
    if "credit_card" not in kinds:
        out.append(
            {
                "key": "no_cards",
                "message": "Add your credit cards to see how much you owe and what's due.",
                "action": "/accounts/new?kind=credit_card",
            }
        )
    if not db.scalar(select(IncomeSource.id).limit(1)):
        out.append(
            {
                "key": "no_income",
                "message": "Add your salary so Finsight can tell what you take home.",
                "action": "/income",
            }
        )
    if "loan" in kinds and "property" not in kinds:
        out.append(
            {
                "key": "no_property",
                "message": "Add your property value to see your housing equity.",
                "action": "/accounts/new?kind=property",
            }
        )
    # FR-DATA / FR-ONB-05: what's missing per account, why it matters, one click to fix
    from finsight.core.clock import today
    from finsight.imports.completeness import overview

    for acc in overview(db, today())["accounts"]:
        for issue in acc["issues"]:
            out.append(
                {"key": f"data_{acc['account_id']}", "message": f"{acc['nickname']}: {issue}", "action": acc["fix"]}
            )
    return out


@router.get("/institutions")
def list_institutions(db: DB, kind: str | None = None):
    q = select(Institution).order_by(Institution.name)
    if kind:
        q = q.where(Institution.kind == kind)
    return [{"id": str(i.id), "code": i.code, "name": i.name, "kind": i.kind} for i in db.scalars(q)]


@router.get("/categories")
def list_categories(db: DB):
    rows = db.scalars(
        select(LedgerAccount).where(LedgerAccount.code.in_(SPENDING_CATEGORIES)).order_by(LedgerAccount.code)
    )
    return [{"code": a.code, "name": a.name} for a in rows]
