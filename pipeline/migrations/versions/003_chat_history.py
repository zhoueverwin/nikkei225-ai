"""Chat history — server-side threads and messages for per-stock chat.

Revision ID: 003_chat_history
Revises: 002_admin_bootstrap
Create Date: 2026-04-22

Adds:
  chat_threads   — one thread per (user_id XOR anon_session, code) stream
  chat_messages  — role/content/blocks per turn; persisted after the assistant
                   stream completes so reloads restore the exact rendering
                   (tool calls, citations, widgets).

Design notes:
  * `user_id` XOR `anon_session` — we enforce this in the CHECK constraint so
    logged-in threads can never be silently re-keyed to an anon cookie.
  * `blocks` is JSONB — the same typed events the SSE stream yields, ordered.
    That way the UI reconstructs a message by replaying blocks, not by parsing
    markdown.
  * Soft archive via `archived_at` — deletes are rare; drafts of the spec
    expect anon threads pruned by a nightly cron, not a hard DELETE.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "003_chat_history"
down_revision: Union[str, None] = "002_admin_bootstrap"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE chat_threads (
            id              TEXT PRIMARY KEY,
            user_id         TEXT REFERENCES users(id) ON DELETE CASCADE,
            anon_session    TEXT,
            code            TEXT NOT NULL,
            title           TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_message_at TIMESTAMPTZ,
            archived_at     TIMESTAMPTZ,
            CONSTRAINT chat_threads_owner_xor CHECK (
                (user_id IS NOT NULL AND anon_session IS NULL)
                OR (user_id IS NULL AND anon_session IS NOT NULL)
            )
        );

        CREATE INDEX idx_chat_threads_user_code
            ON chat_threads(user_id, code, updated_at DESC)
            WHERE user_id IS NOT NULL AND archived_at IS NULL;

        CREATE INDEX idx_chat_threads_anon_code
            ON chat_threads(anon_session, code, updated_at DESC)
            WHERE anon_session IS NOT NULL AND archived_at IS NULL;

        CREATE INDEX idx_chat_threads_anon_updated
            ON chat_threads(updated_at)
            WHERE anon_session IS NOT NULL AND archived_at IS NULL;
        """
    )

    op.execute(
        """
        CREATE TABLE chat_messages (
            id           TEXT PRIMARY KEY,
            thread_id    TEXT NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
            role         TEXT NOT NULL CHECK (role IN ('user','assistant','system')),
            content      TEXT,
            blocks       JSONB NOT NULL DEFAULT '[]'::jsonb,
            token_count  INT,
            model        TEXT,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX idx_chat_msgs_thread_time
            ON chat_messages(thread_id, created_at);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS chat_messages CASCADE;
        DROP TABLE IF EXISTS chat_threads CASCADE;
        """
    )
