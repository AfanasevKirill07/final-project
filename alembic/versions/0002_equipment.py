"""Расширение «оборудование»: собственное состояние в базе.

Таблицы resource_equipment (что есть в переговорке) и
booking_required_equipment (что требует конкретная бронь) с уникальными
ограничениями от дублей.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_equipment"
down_revision: str | None = "0001_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "resource_equipment",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "resource_id",
            sa.Integer(),
            sa.ForeignKey("resources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("equipment", sa.String(50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("resource_id", "equipment", name="uq_resource_equipment_resource_code"),
    )
    op.create_index("ix_resource_equipment_equipment", "resource_equipment", ["equipment"])
    op.create_index("ix_resource_equipment_resource", "resource_equipment", ["resource_id"])

    op.create_table(
        "booking_required_equipment",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "booking_id",
            sa.Integer(),
            sa.ForeignKey("bookings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("equipment", sa.String(50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("booking_id", "equipment", name="uq_booking_required_equipment"),
    )
    op.create_index(
        "ix_booking_required_equipment_booking",
        "booking_required_equipment",
        ["booking_id"],
    )
    op.create_index(
        "ix_booking_required_equipment_equipment",
        "booking_required_equipment",
        ["equipment"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_booking_required_equipment_equipment",
        table_name="booking_required_equipment",
    )
    op.drop_index(
        "ix_booking_required_equipment_booking",
        table_name="booking_required_equipment",
    )
    op.drop_table("booking_required_equipment")
    op.drop_index("ix_resource_equipment_resource", table_name="resource_equipment")
    op.drop_index("ix_resource_equipment_equipment", table_name="resource_equipment")
    op.drop_table("resource_equipment")
