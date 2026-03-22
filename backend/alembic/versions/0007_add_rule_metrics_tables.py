"""Add rule execution and daily performance tables.

Supports F3 dry-run/performance dashboards and runtime rule metrics.
"""

from __future__ import annotations

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public.rule_execution_logs (
            id uuid PRIMARY KEY,
            rule_id uuid NOT NULL REFERENCES public.rules(id),
            transaction_id uuid NOT NULL REFERENCES public.transactions(id),
            matched boolean NOT NULL DEFAULT false,
            action_taken varchar(100) NULL,
            score_delta numeric(7,4) NULL,
            created_at timestamptz NOT NULL DEFAULT NOW()
        );
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public.rule_performance_daily (
            id uuid PRIMARY KEY,
            rule_id uuid NOT NULL REFERENCES public.rules(id),
            day date NOT NULL,
            evaluations integer NOT NULL DEFAULT 0,
            hits integer NOT NULL DEFAULT 0,
            false_positives integer NOT NULL DEFAULT 0,
            false_positive_rate numeric(7,4) NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT NOW(),
            updated_at timestamptz NOT NULL DEFAULT NOW()
        );
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_rule_execution_logs_rule_id ON public.rule_execution_logs (rule_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_rule_execution_logs_transaction_id ON public.rule_execution_logs (transaction_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_rule_execution_logs_created_at ON public.rule_execution_logs (created_at);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_rule_performance_daily_rule_id ON public.rule_performance_daily (rule_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_rule_performance_daily_day ON public.rule_performance_daily (day);"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_rule_performance_daily_rule_day ON public.rule_performance_daily (rule_id, day);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS public.uq_rule_performance_daily_rule_day;")
    op.execute("DROP INDEX IF EXISTS public.idx_rule_performance_daily_day;")
    op.execute("DROP INDEX IF EXISTS public.idx_rule_performance_daily_rule_id;")
    op.execute("DROP INDEX IF EXISTS public.idx_rule_execution_logs_created_at;")
    op.execute("DROP INDEX IF EXISTS public.idx_rule_execution_logs_transaction_id;")
    op.execute("DROP INDEX IF EXISTS public.idx_rule_execution_logs_rule_id;")
    op.execute("DROP TABLE IF EXISTS public.rule_performance_daily;")
    op.execute("DROP TABLE IF EXISTS public.rule_execution_logs;")

