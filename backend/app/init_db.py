"""Create tables, Row-Level Security policies, append-only triggers and seed data.

Idempotent: safe to run at every start. (Move to Alembic migrations before
the first production schema change.)
"""
from datetime import date

from sqlalchemy import select, text

from app.db import Base, engine, system_session
from app.models import APPEND_ONLY_TABLES, TENANT_TABLES, TaxSetting

TENANT_PREDICATE = (
    "(current_setting('app.bypass_rls', true) = 'on' "
    "OR office_id::text = current_setting('app.office_id', true))"
)
OFFICE_PREDICATE = (
    "(current_setting('app.bypass_rls', true) = 'on' "
    "OR id::text = current_setting('app.office_id', true))"
)

APPEND_ONLY_FN = """
CREATE OR REPLACE FUNCTION finity_forbid_change() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'table % is append-only', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;
"""

# Values to VERIFY with a Tunisian accountant before production.
DEFAULT_TAX_SETTINGS = [
    ("vat_rates", {"rates": [19, 13, 7]}, "Taux de TVA en vigueur — à vérifier"),
    ("fodec_rate", {"rate": 1}, "FODEC — à vérifier"),
    ("stamp_duty", {"amount": "1.000"}, "Droit de timbre sur facture — à vérifier"),
    ("withholding_rates", {"rates": [0.5, 1, 1.5, 2.5, 3, 5, 10, 15, 20, 25]}, "Taux de retenue à la source connus — à vérifier"),
]


# Columns added after the first release (create_all does not alter existing tables).
# Move to Alembic before the first production deployment.
ADDED_COLUMNS = [
    "ALTER TABLE journal_entries ADD COLUMN IF NOT EXISTS source_line integer",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS entry_manual boolean DEFAULT false",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS task_id varchar(64)",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS processing_started_at timestamptz",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_secret varchar(300)",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_enabled boolean DEFAULT false",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_last_step bigint",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS contact_email varchar(200)",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS contact_phone varchar(40)",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS expected_docs jsonb",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS inbox_code varchar(40)",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS legal_form varchar(2)",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS teledeclaration boolean DEFAULT false",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS owner_id uuid REFERENCES users(id)",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS monthly_fee numeric(14, 3)",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS ai_mode varchar(10)",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS ai_mode varchar(10)",
    "ALTER TABLE credit_ledger ADD COLUMN IF NOT EXISTS bucket varchar(10)",
    "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS discount_percent integer",
    "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS discount_until date",
    "ALTER TABLE credit_ledger ADD COLUMN IF NOT EXISTS expires_at timestamptz",
]


def add_missing_columns() -> None:
    with engine.begin() as conn:
        for sql in ADDED_COLUMNS:
            conn.execute(text(sql))


def apply_rls() -> None:
    with engine.begin() as conn:
        for table in TENANT_TABLES:
            conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            conn.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
            conn.execute(text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
            conn.execute(text(
                f"CREATE POLICY tenant_isolation ON {table} "
                f"USING {TENANT_PREDICATE} WITH CHECK {TENANT_PREDICATE}"
            ))
        conn.execute(text("ALTER TABLE offices ENABLE ROW LEVEL SECURITY"))
        conn.execute(text("ALTER TABLE offices FORCE ROW LEVEL SECURITY"))
        conn.execute(text("DROP POLICY IF EXISTS tenant_isolation ON offices"))
        conn.execute(text(
            f"CREATE POLICY tenant_isolation ON offices USING {OFFICE_PREDICATE} WITH CHECK {OFFICE_PREDICATE}"
        ))
        conn.execute(text(APPEND_ONLY_FN))
        for table in APPEND_ONLY_TABLES:
            conn.execute(text(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}"))
            conn.execute(text(
                f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION finity_forbid_change()"
            ))


def seed_tax_settings() -> None:
    with system_session() as db:
        for key, value, note in DEFAULT_TAX_SETTINGS:
            exists = db.scalar(select(TaxSetting).where(TaxSetting.key == key))
            if not exists:
                db.add(TaxSetting(key=key, value=value, valid_from=date(2026, 1, 1), note=note))


def init_db() -> None:
    Base.metadata.create_all(engine)
    add_missing_columns()
    apply_rls()
    seed_tax_settings()


if __name__ == "__main__":
    init_db()
    print("database ready")
