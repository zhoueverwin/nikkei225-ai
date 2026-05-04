"""Bootstrap admin user.

Revision ID: 002_admin_bootstrap
Revises: 001_auth_billing
Create Date: 2026-04-19

Inserts the founder as the first admin. Password is null — set it via the
/api/auth/forgot → /api/auth/reset flow after the first email deploy, or via
a manual psql update with a bcrypt hash.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Sequence, Union
from uuid import uuid4

from alembic import op

# Make project root importable so we can pull ADMIN_EMAIL from config.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from config import ADMIN_EMAIL  # noqa: E402

revision: str = "002_admin_bootstrap"
down_revision: Union[str, None] = "001_auth_billing"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        f"""
        INSERT INTO users (id, email, name, tier, role, auth_provider, email_verified_at)
        VALUES (
            '{uuid4()}',
            '{ADMIN_EMAIL}',
            'Admin',
            'pro',
            'admin',
            'password',
            NOW()
        )
        ON CONFLICT (email) DO UPDATE SET role = 'admin', tier = 'pro';
        """
    )


def downgrade() -> None:
    op.execute(f"DELETE FROM users WHERE email = '{ADMIN_EMAIL}';")
