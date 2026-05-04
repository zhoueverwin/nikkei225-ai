"""
Claude CLI wrapper. All LLM calls go through this module.

Uses `claude -p --output-format text` subprocess — NOT the Anthropic SDK.

IMPORTANT: agent prompts do pure text generation. We explicitly disable all
tools, MCP servers, and session persistence so that:
  (a) the LLM can't spawn Bash/WebFetch/Agent calls mid-prompt (orders of
      magnitude slower + can trigger browser-open side effects),
  (b) user MCP servers (Figma, Google Drive, Canva) don't pop auth browsers,
  (c) hooks/skills/CLAUDE.md aren't re-parsed on every subprocess call.

All data the agents need is injected into the prompt itself.
"""

from __future__ import annotations

import asyncio
import subprocess
import time

from agents.shared.config import CLI_TIMEOUT, DEFAULT_MODEL, MAX_OUTPUT_TOKENS, TEMPERATURE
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
_CLAUDE_ARGV = [
    "claude",
    "-p",
    "--output-format", "text",
    "--tools", "",
    "--strict-mcp-config",
    "--no-session-persistence",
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


class LLMClient:
    """Calls Claude via the CLI subprocess."""

    def call_sync(
        self,
        prompt: str,
        system_prompt: str = "",
        config: LLMCallConfig | None = None,
    ) -> LLMResponse:
        cfg = config or _default_config()
        full_prompt = _build_prompt(prompt, system_prompt)

        start = time.perf_counter()
        try:
            result = subprocess.run(
                _CLAUDE_ARGV,
                input=full_prompt,
                capture_output=True,
                text=True,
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
        in_tokens = _estimate_tokens(full_prompt)
        out_tokens = _estimate_tokens(content)

        print(f"[LLM] {latency}ms | ~{in_tokens} in | ~{out_tokens} out")

        return LLMResponse(
            content=content,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            model=cfg.model,
            latency_ms=latency,
        )

    async def call(
        self,
        prompt: str,
        system_prompt: str = "",
        config: LLMCallConfig | None = None,
    ) -> LLMResponse:
        cfg = config or _default_config()
        full_prompt = _build_prompt(prompt, system_prompt)

        start = time.perf_counter()
        try:
            proc = await asyncio.create_subprocess_exec(
                *_CLAUDE_ARGV,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=full_prompt.encode()),
                timeout=cfg.timeout_seconds,
            )
            content = stdout.decode().strip()
            if not content and stderr:
                content = f"[LLM ERROR] {stderr.decode().strip()}"
        except asyncio.TimeoutError:
            content = "[LLM ERROR] Timeout"
            try:
                proc.kill()
            except Exception:
                pass
        except FileNotFoundError:
            content = "[LLM ERROR] claude CLI not found"

        latency = int((time.perf_counter() - start) * 1000)
        in_tokens = _estimate_tokens(full_prompt)
        out_tokens = _estimate_tokens(content)

        print(f"[LLM] {latency}ms | ~{in_tokens} in | ~{out_tokens} out")

        return LLMResponse(
            content=content,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            model=cfg.model,
            latency_ms=latency,
        )
