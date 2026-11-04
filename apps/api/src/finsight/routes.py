"""HTTP layer: one router per module (thin validation → service → response).

Every route requires a session, and CSRF on writes (each module router carries `protected`).
"""

from fastapi import APIRouter

from finsight.accounts.router import router as accounts
from finsight.assistant.router import router as assistant
from finsight.bnpl.router import router as bnpl
from finsight.budgets.router import router as budgets
from finsight.cards.router import router as cards
from finsight.cards.router_p4 import router as cards_p4
from finsight.commitments.router import router as commitments
from finsight.debtcal.router import router as debtcal
from finsight.discovery.router import router as discovery
from finsight.forecast.router import router as forecast
from finsight.funds.router import router as funds
from finsight.imports.router import router as imports
from finsight.income.router import router as income
from finsight.instalments.router import router as instalments
from finsight.loans.router import router as loans
from finsight.loans.router_p4 import router as loans_p4
from finsight.relationships.router import router as relationships
from finsight.reports.router import router as reports
from finsight.settings.router import router as settings
from finsight.spending.router import router as spending
from finsight.statutory.router import router as statutory
from finsight.transactions.router import router as transactions

router = APIRouter()
for r in (
    settings,
    accounts,
    transactions,
    funds,
    loans_p4,
    loans,
    cards_p4,
    cards,
    instalments,
    income,
    commitments,
    discovery,
    reports,
    imports,
    statutory,
    spending,
    relationships,
    bnpl,
    debtcal,
    assistant,
    forecast,
    budgets,
):
    router.include_router(r)

__all__ = ["router"]
