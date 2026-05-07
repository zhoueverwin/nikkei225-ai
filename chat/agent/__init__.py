"""Dexter-inspired agentic chat system for Nikkei225 AI.

Public API:
    from chat.agent import run, AgentConfig, Message
"""
from chat.agent.types import (
    AgentConfig,
    AgentEvent,
    Message,
    ApprovalDecision,
    TokenUsage,
    ChannelProfile,
)


def run(*args, **kwargs):
    """Lazy import to avoid pulling agent.py at module load time."""
    from chat.agent.agent import run as _run
    return _run(*args, **kwargs)


__all__ = [
    "run",
    "AgentConfig",
    "AgentEvent",
    "Message",
    "ApprovalDecision",
    "TokenUsage",
    "ChannelProfile",
]
