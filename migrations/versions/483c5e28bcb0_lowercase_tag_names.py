"""lowercase_tag_names

Revision ID: 483c5e28bcb0
Revises: 2b0b2e299f87
Create Date: 2026-12-13 22:02:18.674380

"""
from typing import Sequence, Union

import sqlmodel
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '483c5e28bcb0'
down_revision: Union[str, Sequence[str], None] = '2b0b2e299f87'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TAGS = [
    ("EXPRESS", "express"),
    ("STANDARD", "standard"),
    ("FRAGILE", "fragile"),
    ("HEAVY", "heavy"),
    ("INTERNATIONAL", "international"),
    ("DOMESTIC", "domestic"),
    ("TEMPERATURE_CONTROLLED", "temperature_controlled"),
    ("GIFT", "gift"),
    ("RETURN", "return"),
    ("DOCUMENTS", "documents"),
]


def upgrade() -> None:
    for upper, lower in TAGS:
        op.execute(
            f"ALTER TYPE tagname RENAME VALUE '{upper}' TO '{lower}';"
        )


def downgrade() -> None:
    for upper, lower in TAGS:
        op.execute(
            f"ALTER TYPE tagname RENAME VALUE '{lower}' TO '{upper}';"
        )