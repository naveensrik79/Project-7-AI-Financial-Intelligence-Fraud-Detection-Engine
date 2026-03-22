"""F18: Fix notifications.type enum type name alignment.

The ORM model uses Enum(NotificationType, name="notification_type_enum").
Some Supabase environments end up with enum types named `notificationtype`
instead, which causes Notification inserts to fail with DatatypeMismatchError.
These failures are swallowed by best-effort notification dispatch, leaving the
in-app notification center empty.
"""

from __future__ import annotations

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def _create_enum_if_missing(pg_type_name: str, labels: list[str]) -> None:
    labels_sql = ", ".join([f"'{v}'" for v in labels])
    ddl = f"""
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1
            FROM pg_type t
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE t.typname = '{pg_type_name}' AND n.nspname = 'public'
        ) THEN
            CREATE TYPE public.{pg_type_name} AS ENUM ({labels_sql});
        END IF;
    END$$;
    """
    op.execute(ddl)


def _alter_enum_column_if_needed(table_name: str, column_name: str, expected_type: str) -> None:
    ddl = f"""
    DO $$
    BEGIN
        IF EXISTS (
            SELECT 1
            FROM information_schema.columns c
            WHERE c.table_schema = 'public'
              AND c.table_name = '{table_name}'
              AND c.column_name = '{column_name}'
              AND c.udt_name <> '{expected_type}'
        ) THEN
            ALTER TABLE public.{table_name}
              ALTER COLUMN {column_name}
              TYPE public.{expected_type}
              USING {column_name}::text::public.{expected_type};
        END IF;
    END$$;
    """
    op.execute(ddl)


def upgrade() -> None:
    _create_enum_if_missing(
        "notification_type_enum",
        ["fraud_alert", "case_update", "system", "rule_trigger", "model_update"],
    )
    _alter_enum_column_if_needed("notifications", "type", "notification_type_enum")


def downgrade() -> None:
    return None

