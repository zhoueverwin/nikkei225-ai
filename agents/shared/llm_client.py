"""
Agent LLM client. Pluggable backend via AGENT_LLM_BACKEND env var:
  - "claude"   (default): Claude CLI subprocess (`claude -p --output-format text`)
  - "deepseek":           DeepSeek HTTP API (OpenAI-compatible /v1/chat/completions)

Both backends produce text-only responses (no tool use). Switch backends to
A/B test analysis quality vs. latency vs. cost without touching agent code.

DeepSeek pricing (vs Claude Sonnet for reference):
  deepseek-chat      $0.27/M in,  $1.10/M out  (~30× cheaper than Sonnet)
  deepseek-reasoner  $0.55/M in,  $2.19/M out  (~10× cheaper than Sonnet, slower)
  Claude Sonnet 4    $3.00/M in, $15.00/M out
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time

from agents.shared.config import (
    AGENT_LLM_BACKEND,
    CLAUDE_AGENT_MODEL,
    CLI_TIMEOUT,
    DEEPSEEK_AGENT_BASE_URL,
    DEEPSEEK_AGENT_MODEL,
    DEFAULT_MODEL,
    MAX_OUTPUT_TOKENS,
    TEMPERATURE,
)
from agents.shared.types import LLMCallConfig, LLMResponse


# Base argv for every agent LLM call. Flags explained:
#   -p                           print mode (non-interactive)
#   --output-format text         plain text (no JSON wrapper)
#   --tools ""                   disable ALL tools — prevents Bash/WebFetch/Agent
#                                recursion and browser-open side effects
#   --strict-mcp-config          ignore user MCP servers; with no --mcp-config
#                                supplied, this means zero MCP servers load
#   --no-session-persistence     don't write session state to disk (only valid
#                                with --print, which we always use)
#   --model <id>                 pin to the configured Claude model — without this
#                                the CLI falls back to whatever the user last
#                                selected interactively (often unpredictable for
#                                automation).
_CLAUDE_ARGV = [
    "claude",
    "-p",
    "--output-format", "text",
    "--tools", "",
    "--strict-mcp-config",
    "--no-session-persistence",
    "--model", CLAUDE_AGENT_MODEL,
]


def _default_config() -> LLMCallConfig:
    return LLMCallConfig(
        model=DEFAULT_MODEL,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        temperature=TEMPERATURE,
        timeout_seconds=CLI_TIMEOUT,
    )


def _build_prompt(prompt: str, system_prompt: str = "") -> str:
    if system_prompt:
        return system_prompt + "\n\n" + prompt
    return prompt


def _estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / 3.5))


# ---------------------------------------------------------------------------
# Claude CLI backend
# ---------------------------------------------------------------------------

def _claude_call_sync(prompt: str, cfg: LLMCallConfig) -> tuple[str, int, int, int]:
    start = time.perf_counter()
    try:
        result = subprocess.run(
            _CLAUDE_ARGV, input=prompt, capture_output=True, text=True,
            timeout=cfg.timeout_seconds,
        )
        content = result.stdout.strip()
        if not content and result.stderr:
            content = f"[LLM ERROR] {result.stderr.strip()}"
    except subprocess.TimeoutExpired:
        content = "[LLM ERROR] Timeout"
    except FileNotFoundError:
        content = "[LLM ERROR] claude CLI not found"
    latency = int((time.perf_counter() - start) * 1000)
    return content, _estimate_tokens(prompt), _estimate_tokens(content), latency


async def _claude_call_async(prompt: str, cfg: LLMCallConfig) -> tuple[str, int, int, int]:
    start = time.perf_counter()
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *_CLAUDE_ARGV, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(input=prompt.encode()),
            timeout=cfg.timeout_seconds,
        )
        content = stdout.decode().strip()
        if not content and stderr:
            content = f"[LLM ERROR] {stderr.decode().strip()}"
    except asyncio.TimeoutError:
        content = "[LLM ERROR] Timeout"
        if proc:
            try: proc.kill()
            except Exception: pass
    except FileNotFoundError:
        content = "[LLM ERROR] claude CLI not found"
    latency = int((time.perf_counter() - start) * 1000)
    return content, _estimate_tokens(prompt), _estimate_tokens(content), latency


# ---------------------------------------------------------------------------
# DeepSeek HTTP backend (OpenAI-compatible /v1/chat/completions)
# ---------------------------------------------------------------------------

def _deepseek_payload(prompt: str, system_prompt: str, cfg: LLMCallConfig) -> dict:
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    return {
        "model": DEEPSEEK_AGENT_MODEL,
        "messages": messages,
        "max_tokens": cfg.max_output_tokens,
        "temperature": cfg.temperature,
        "stream": False,
    }


def _deepseek_call_sync(prompt: str, system_prompt: str, cfg: LLMCallConfig) -> tuple[str, int, int, int]:
    import requests
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        # Fall back to the project-wide default in config.py
        try:
            from config import DEEPSEEK_API_KEY as _default_key
            api_key = _default_key
        except Exception:
            api_key = None
    if not api_key:
        return "[LLM ERROR] DEEPSEEK_API_KEY not set", 0, 0, 0
    url = f"{DEEPSEEK_AGENT_BASE_URL}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = _deepseek_payload(prompt, system_prompt, cfg)
    start = time.perf_counter()
    try:
        r = requests.post(url, headers=headers, json=payload, timeout=cfg.timeout_seconds)
        r.raise_for_status()
        data = r.json()
        content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
        usage = data.get("usage", {}) or {}
        in_tokens = usage.get("prompt_tokens") or _estimate_tokens(prompt)
        out_tokens = usage.get("completion_tokens") or _estimate_tokens(content)
    except Exception as e:
        content = f"[LLM ERROR] DeepSeek: {type(e).__name__}: {str(e)[:200]}"
        in_tokens = _estimate_tokens(prompt)
        out_tokens = _estimate_tokens(content)
    latency = int((time.perf_counter() - start) * 1000)
    return content, in_tokens, out_tokens, latency


async def _deepseek_call_async(prompt: str, system_prompt: str, cfg: LLMCallConfig) -> tuple[str, int, int, int]:
    # Run sync HTTP call in a thread; DeepSeek calls are 5-30s for reasoning model.
    return await asyncio.to_thread(_deepseek_call_sync, prompt, system_prompt, cfg)


# ---------------------------------------------------------------------------
# Public client — backend dispatch
# ---------------------------------------------------------------------------

class LLMClient:
    """Pluggable LLM client. Backend chosen by config.AGENT_LLM_BACKEND."""

    def __init__(self, backend: str | None = None):
        self.backend = (backend or AGENT_LLM_BACKEND).lower()

    def _model_label(self) -> str:
        return DEEPSEEK_AGENT_MODEL if self.backend == "deepseek" else DEFAULT_MODEL

    def call_sync(
        self,
        prompt: str,
        system_prompt: str = "",
        config: LLMCallConfig | None = None,
    ) -> LLMResponse:
        cfg = config or _default_config()
        if self.backend == "deepseek":
            content, in_tokens, out_tokens, latency = _deepseek_call_sync(prompt, system_prompt, cfg)
        else:
            full = _build_prompt(prompt, system_prompt)
            content, in_tokens, out_tokens, latency = _claude_call_sync(full, cfg)
        print(f"[LLM:{self.backend}] {latency}ms | ~{in_tokens} in | ~{out_tokens} out")
        return LLMResponse(
            content=content, input_tokens=in_tokens, output_tokens=out_tokens,
            model=self._model_label(), latency_ms=latency,
        )

    async def call(
        self,
        prompt: str,
        system_prompt: str = "",
        config: LLMCallConfig | None = None,
    ) -> LLMResponse:
        cfg = config or _default_config()
        if self.backend == "deepseek":
            content, in_tokens, out_tokens, latency = await _deepseek_call_async(prompt, system_prompt, cfg)
        else:
            full = _build_prompt(prompt, system_prompt)
            content, in_tokens, out_tokens, latency = await _claude_call_async(full, cfg)
        print(f"[LLM:{self.backend}] {latency}ms | ~{in_tokens} in | ~{out_tokens} out")
        return LLMResponse(
            content=content, input_tokens=in_tokens, output_tokens=out_tokens,
            model=self._model_label(), latency_ms=latency,
        )
