"""merge specialist platform and display ids heads

Revision ID: 20261209_0015
Revises: 20261207_0013, 20261208_0014
"""

from typing import Sequence, Union

revision: str = "20261209_0015"
down_revision: Union[str, Sequence[str], None] = (
    "20261207_0013",
    "20261208_0014",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
