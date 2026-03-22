"""Add model training run tracking (F2.8).

Persists retraining workflow runs so the UI can display feedback + metrics history.
"""

from __future__ import annotations

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public.model_training_runs (
            id uuid PRIMARY KEY,
            model_id uuid NOT NULL REFERENCES public.ml_models(id),
            trigger_reason varchar(500) NOT NULL DEFAULT 'feedback_loop',
            feedback_counts jsonb NOT NULL DEFAULT '{}'::jsonb,
            status varchar(50) NOT NULL DEFAULT 'active',
            metrics_after jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT NOW(),
            updated_at timestamptz NOT NULL DEFAULT NOW()
        );
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_model_training_runs_model_id ON public.model_training_runs (model_id);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS public.idx_model_training_runs_model_id;")
    op.execute("DROP TABLE IF EXISTS public.model_training_runs;")

