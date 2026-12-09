"""Один running-запуск на источник (partial unique index)

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Перед созданием partial unique index закрываем возможные дубли running.
    op.execute(
        "UPDATE collection_runs SET status = 'failed', finished_at = now(), "
        "errors = '[\"migration 0004: stale running run\"]'::jsonb "
        "WHERE status = 'running'"
    )
    op.create_index(
        "uq_collection_runs_running_source",
        "collection_runs",
        ["source"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_index("uq_collection_runs_running_source", table_name="collection_runs")
