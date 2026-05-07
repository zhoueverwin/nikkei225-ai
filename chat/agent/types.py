"""Agent event types and config — port of dexter/src/agent/types.ts."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional, Union

ApprovalDecision = Literal["allow-once", "allow-session", "deny"]
StreamMode = Literal["requesting", "thinking", "responding", "tool-input", "tool-use"]


@dataclass(frozen=True)
class ChannelProfile:
    label: str
    preamble: str
    behavior: list[str]
    response_format: list[str]
    tables: Optional[str] = None


@dataclass
class Message:
    """OpenAI/DeepSeek-shaped message dict wrapper."""
    role: str  # 'user' | 'assistant' | 'system' | 'tool'
    content: Optional[str] = None
    tool_calls: Optional[list[dict]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None

    def to_dict(self) -> dict:
        d: dict[str, Any] = {"role": self.role}
        if self.content is not None:
            d["content"] = self.content
        if self.tool_calls:
            d["tool_calls"] = self.tool_calls
        if self.tool_call_id is not None:
            d["tool_call_id"] = self.tool_call_id
        if self.name is not None:
            d["name"] = self.name
        return d


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class AgentConfig:
    model: str = "deepseek-chat"
    model_provider: str = "deepseek"
    max_iterations: int = 5
    channel: str = "web_chat"
    memory_enabled: bool = True
    company_context: Optional[dict] = None
    tier: str = "free"
    thread_id: Optional[str] = None
    request_tool_approval: Optional[Callable[[dict], ApprovalDecision]] = None
    session_approved_tools: set[str] = field(default_factory=set)


# --- Events ---------------------------------------------------------------

@dataclass(frozen=True)
class ThinkingEvent:
    type: Literal["thinking"] = "thinking"
    message: str = ""


@dataclass(frozen=True)
class ToolStartEvent:
    type: Literal["tool_start"] = "tool_start"
    tool: str = ""
    args: dict = field(default_factory=dict)
    tool_call_id: str = ""


@dataclass(frozen=True)
class ToolEndEvent:
    type: Literal["tool_end"] = "tool_end"
    tool: str = ""
    args: dict = field(default_factory=dict)
    summary_for_llm: str = ""
    widget: Optional[dict] = None
    citations: list[dict] = field(default_factory=list)
    duration_ms: int = 0
    tool_call_id: str = ""


@dataclass(frozen=True)
class ToolErrorEvent:
    type: Literal["tool_error"] = "tool_error"
    tool: str = ""
    error: str = ""
    tool_call_id: str = ""


@dataclass(frozen=True)
class ToolLimitEvent:
    type: Literal["tool_limit"] = "tool_limit"
    tool: str = ""
    warning: str = ""
    blocked: bool = False


@dataclass(frozen=True)
class StreamProgressEvent:
    type: Literal["stream_progress"] = "stream_progress"
    char_delta: int = 0
    text_delta: str = ""
    mode: StreamMode = "responding"


@dataclass(frozen=True)
class MicrocompactEvent:
    type: Literal["microcompact"] = "microcompact"
    cleared: int = 0
    tokens_saved: int = 0


@dataclass(frozen=True)
class MemoryRecalledEvent:
    type: Literal["memory_recalled"] = "memory_recalled"
    memo_count: int = 0


@dataclass(frozen=True)
class ContextClearedEvent:
    type: Literal["context_cleared"] = "context_cleared"
    cleared_count: int = 0
    kept_count: int = 0


@dataclass(frozen=True)
class DoneEvent:
    type: Literal["done"] = "done"
    answer: str = ""
    iterations: int = 0
    duration_ms: int = 0
    token_usage: Optional[TokenUsage] = None


AgentEvent = Union[
    ThinkingEvent,
    ToolStartEvent,
    ToolEndEvent,
    ToolErrorEvent,
    ToolLimitEvent,
    StreamProgressEvent,
    MicrocompactEvent,
    MemoryRecalledEvent,
    ContextClearedEvent,
    DoneEvent,
]
