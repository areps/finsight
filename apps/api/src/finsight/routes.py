"""HTTP layer: one router per module (thin validation → service → response).

Every route requires a session, and CSRF on writes (each module router carries `protected`).
"""

from fastapi import APIRouter

from finsight.accounts.router import router as accounts
from finsight.cards.router import router as cards
from finsight.commitments.router import router as commitments
from finsight.discovery.router import router as discovery
from finsight.funds.router import router as funds
from finsight.imports.router import router as imports
from finsight.income.router import router as income
from finsight.loans.router import router as loans
from finsight.relationships.router import router as relationships
from finsight.reports.router import router as reports
from finsight.settings.router import router as settings
from finsight.spending.router import router as spending
from finsight.statutory.router import router as statutory
from finsight.transactions.router import router as transactions

router = APIRouter()
for r in (
    settings, accounts, transactions, funds, loans, cards, income, commitments, discovery,
    reports, imports, statutory, spending, relationships,
):  # fmt: skip
    router.include_router(r)

__all__ = ["router"]
