"""FIEA (金商法) uniform-distribution audit log.

Every delivery of agent-generated content or premium report content is logged
here. The goal is to prove, if regulators ask, that identical content was
distributed uniformly to all subscribers of the same tier — i.e. that we are
operating as 情報提供業 and not 投資助言業.

Never remove or edit this log in production. Read-only for everyone but the
writer.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from pipeline.pg import get_connection


def log_delivery(
    user_id: str | None,
    action: str,  # e.g. 'rapid_rating.generate', 'deep_research.read', 'premium_report.read'
    resource: str,  # e.g. 'company:9984', 'report:abc-123'
    metadata: dict[str, Any] | None = None,
) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO audit_log (id, user_id, action, resource, metadata, created_at)
                   VALUES (%s, %s, %s, %s, %s::jsonb, NOW())""",
                (
                    str(uuid4()),
                    user_id,
                    action,
                    resource,
                    json.dumps(metadata or {}, ensure_ascii=False),
                ),
            )
        conn.commit()
