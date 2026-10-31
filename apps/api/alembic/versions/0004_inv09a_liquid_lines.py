"""INV-09a tightened: a classification-type journal may touch a liquid account only with fund-movement lines
(relabelling money in place). Previously only the 'cash_movement' role was refused, so a mislabelled line could
move cash unnoticed (code review CR-F9).

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

CLASSIFICATION_KINDS = ("classify_unresolved", "reclassification", "fund_movement", "loan_allocation",
                        "loan_accrual", "salary_breakdown", "salary_breakdown_revision", "epf_reconciliation",
                        "recategorise")
KINDS_SQL = ", ".join(f"'{k}'" for k in CLASSIFICATION_KINDS)


def _function(liquid_rule: bool) -> str:
    extra = f"""
      IF k IN ({KINDS_SQL}) AND EXISTS (
          SELECT 1 FROM posting p JOIN ledger_account a ON a.id = p.ledger_account_id
          WHERE p.journal_id = NEW.journal_id AND a.is_liquid AND p.line_role <> 'fund_movement') THEN
        RAISE EXCEPTION 'journal % of kind % may only relabel money on bank/cash/eWallet accounts (INV-09a)',
          NEW.journal_id, k USING ERRCODE = '23514';
      END IF;""" if liquid_rule else ""
    return f"""
    CREATE OR REPLACE FUNCTION finsight_check_journal() RETURNS trigger AS $$
    DECLARE s numeric; n integer; k text; bad integer;
    BEGIN
      SELECT coalesce(sum(amount),0), count(*) INTO s, n FROM posting WHERE journal_id = NEW.journal_id;
      IF s <> 0 OR n < 2 THEN
        RAISE EXCEPTION 'journal % unbalanced (sum %, lines %)', NEW.journal_id, s, n USING ERRCODE = '23514';
      END IF;
      SELECT count(*) INTO bad FROM (
        SELECT ledger_account_id FROM posting
        WHERE journal_id = NEW.journal_id AND line_role = 'fund_movement'
        GROUP BY ledger_account_id HAVING sum(amount) <> 0) x;
      IF bad > 0 THEN
        RAISE EXCEPTION 'journal % fund movement does not net to zero per account', NEW.journal_id
          USING ERRCODE = '23514';
      END IF;
      SELECT kind INTO k FROM journal WHERE id = NEW.journal_id;
      IF k IN ({KINDS_SQL}) AND EXISTS (
          SELECT 1 FROM posting WHERE journal_id = NEW.journal_id AND line_role = 'cash_movement') THEN
        RAISE EXCEPTION 'journal % of kind % may not move cash (INV-09a)', NEW.journal_id, k
          USING ERRCODE = '23514';
      END IF;{extra}
      RETURN NULL;
    END $$ LANGUAGE plpgsql;
    """


def upgrade() -> None:
    op.execute(_function(True))


def downgrade() -> None:
    op.execute(_function(False))
