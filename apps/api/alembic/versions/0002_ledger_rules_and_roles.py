"""Ledger rules enforced by PostgreSQL + least-privilege app role (ADR-0002).

INV-01 balanced journals · INV-08 immutability · leaf-only postings · F1 fund placement ·
F4 fund movements net zero · INV-09a no cash in classification journals · 9200 needs a loan ref.

Revision ID: 0002
Revises: 0001
"""
import os

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

CLASSIFICATION_KINDS = ("classify_unresolved", "reclassification", "fund_movement", "loan_allocation",
                        "loan_accrual", "salary_breakdown", "salary_breakdown_revision", "epf_reconciliation",
                        "recategorise")
KINDS_SQL = ", ".join(f"'{k}'" for k in CLASSIFICATION_KINDS)
LEDGER_TABLES = ("journal", "posting", "posting_evidence")


def upgrade() -> None:
    op.execute(f"""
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
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql;

    CREATE CONSTRAINT TRIGGER posting_journal_rules AFTER INSERT ON posting
      DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION finsight_check_journal();

    CREATE OR REPLACE FUNCTION finsight_check_posting() RETURNS trigger AS $$
    DECLARE acc record; f record;
    BEGIN
      SELECT is_leaf, archived, is_liquid, code INTO acc FROM ledger_account WHERE id = NEW.ledger_account_id;
      IF NOT acc.is_leaf OR acc.archived THEN
        RAISE EXCEPTION 'account % cannot receive postings', acc.code USING ERRCODE = '23514';
      END IF;
      IF NEW.fund_id IS NOT NULL THEN
        SELECT offset_account_id INTO f FROM fund WHERE id = NEW.fund_id;
        IF NOT acc.is_liquid AND (f.offset_account_id IS NULL OR f.offset_account_id <> NEW.ledger_account_id) THEN
          RAISE EXCEPTION 'fund tag not allowed on account % (F1)', acc.code USING ERRCODE = '23514';
        END IF;
      END IF;
      IF acc.code = '9200' AND NEW.ref_account_id IS NULL THEN
        RAISE EXCEPTION '9200 postings need a loan reference' USING ERRCODE = '23514';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql;

    CREATE TRIGGER posting_rules BEFORE INSERT ON posting FOR EACH ROW EXECUTE FUNCTION finsight_check_posting();

    CREATE OR REPLACE FUNCTION finsight_immutable() RETURNS trigger AS $$
    BEGIN
      RAISE EXCEPTION 'posted ledger rows are immutable (%)', TG_TABLE_NAME USING ERRCODE = '42501';
    END $$ LANGUAGE plpgsql;
    """)
    for t in LEDGER_TABLES:
        op.execute(f"CREATE TRIGGER {t}_immutable BEFORE UPDATE OR DELETE ON {t} "
                   f"FOR EACH ROW EXECUTE FUNCTION finsight_immutable();")

    app_pw = os.environ.get("FINSIGHT_DB_APP_PASSWORD", "finsight_app_dev").replace("'", "''")
    op.execute(f"""
    DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finsight_app') THEN
        CREATE ROLE finsight_app LOGIN PASSWORD '{app_pw}';
      END IF;
    END $$;
    GRANT USAGE ON SCHEMA public TO finsight_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO finsight_app;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO finsight_app;
    REVOKE UPDATE, DELETE, TRUNCATE ON journal, posting, posting_evidence FROM finsight_app;
    REVOKE ALL ON alembic_version FROM finsight_app;
    GRANT SELECT ON alembic_version TO finsight_app;
    """)


def downgrade() -> None:
    for t in LEDGER_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {t}_immutable ON {t};")
    op.execute("""
    DROP TRIGGER IF EXISTS posting_rules ON posting;
    DROP TRIGGER IF EXISTS posting_journal_rules ON posting;
    DROP FUNCTION IF EXISTS finsight_immutable();
    DROP FUNCTION IF EXISTS finsight_check_posting();
    DROP FUNCTION IF EXISTS finsight_check_journal();
    REVOKE ALL ON ALL TABLES IN SCHEMA public FROM finsight_app;
    REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM finsight_app;
    REVOKE USAGE ON SCHEMA public FROM finsight_app;
    """)
