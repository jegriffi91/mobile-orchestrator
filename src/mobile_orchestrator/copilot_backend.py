"""GitHub Copilot CLI as an LLM backend.

Spawns ``copilot -p <prompt>`` as a subprocess and treats stdout as the model's
response. Drop-in replacement for ``ChatAnthropic`` from the orchestrator's
perspective — exposes ``ainvoke(messages)`` returning an ``AIMessage``.

Why a subprocess instead of a Python HTTP client: GitHub Copilot's API uses
OAuth tokens tied to a user account and isn't generally callable from a script.
The CLI handles auth via the user's existing ``gh`` / ``copilot login`` session,
which is the only path for environments where Anthropic API keys aren't issued.

Limitations vs the Anthropic-direct path:
- No per-call token counts (CostMeter records duration_ms instead).
- No prompt caching (``cache_control`` blocks flatten to plain system text).
- Per-call latency ~2-5s higher due to subprocess spawn + cold model load.

The agent is run in a sandboxed configuration: builtin MCPs disabled, temp
directory access denied, bash env disabled, custom instructions ignored, remote
control off. Our prompts (Router: "output one word"; Coder: "output a unified
diff") don't trigger tool use, but the flags are defensive.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage


@dataclass
class CopilotResult:
    """What the executor returns to the chat model wrapper."""

    returncode: int
    stdout: str
    stderr: str
    duration_ms: int


Executor = Callable[[Sequence[str]], Awaitable[CopilotResult]]


async def _real_executor(cmd: Sequence[str]) -> CopilotResult:
    """Production executor: spawn ``copilot`` via ``asyncio.create_subprocess_exec``."""
    start = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    duration_ms = int((time.monotonic() - start) * 1000)
    return CopilotResult(
        returncode=proc.returncode or 0,
        stdout=out.decode("utf-8", errors="replace"),
        stderr=err.decode("utf-8", errors="replace"),
        duration_ms=duration_ms,
    )


def flatten_messages(messages: list[BaseMessage]) -> str:
    """Collapse a SystemMessage + HumanMessage chain into one prompt string.

    ``cache_control`` block-list content (used by S3 with Anthropic) flattens to
    its plain ``text`` payload — Copilot CLI has no caching directive.

    System prompts are wrapped in ``<system>...</system>`` so the model sees the
    persona/instruction separately from the user request.
    """
    parts: list[str] = []
    for m in messages:
        content: Any = m.content
        if isinstance(content, list):
            content = "\n".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
        elif not isinstance(content, str):
            content = str(content)

        if isinstance(m, SystemMessage):
            parts.append(f"<system>\n{content}\n</system>")
        elif isinstance(m, HumanMessage):
            parts.append(content)
        else:
            parts.append(content)
    return "\n\n".join(parts)


def build_command(
    *,
    prompt: str,
    binary: str = "copilot",
    model: str | None = None,
    effort: str = "low",
    extra_flags: Sequence[str] = (),
) -> list[str]:
    """Construct the argv for a single Copilot CLI invocation.

    Pulled out so tests can assert on the command shape without spawning anything.
    """
    cmd: list[str] = [
        binary,
        "-p",
        prompt,
        "--silent",  # response-only output (no stats/banners)
        "--allow-all-tools",  # required for non-interactive mode per the CLI help
        "--no-color",  # avoid ANSI escapes in stdout
        "--no-custom-instructions",  # don't merge in AGENTS.md
        "--no-auto-update",  # don't update mid-call
        "--no-remote",  # disable remote session control
        "--no-bash-env",  # don't propagate BASH_ENV into the agent
        "--disable-builtin-mcps",  # disable the github MCP that Copilot ships
        "--disallow-temp-dir",  # block /tmp access
        "--stream",
        "off",
        "--effort",
        effort,
        "--output-format",
        "text",
    ]
    if model:
        cmd.extend(["--model", model])
    cmd.extend(extra_flags)
    return cmd


@dataclass
class CopilotCLIChatModel:
    """LLM-shaped wrapper around ``copilot -p``.

    Compatible with the subset of ``ChatAnthropic`` that the orchestrator uses:
    a single ``async def ainvoke(messages)`` that returns an ``AIMessage``.
    """

    model: str | None = None
    effort: str = "low"  # 'low' | 'medium' | 'high' | 'xhigh'
    binary: str = "copilot"
    timeout_s: float = 180.0
    executor: Executor | None = None
    last_duration_ms: int = field(default=0, init=False)
    usage_metadata: dict[str, int] = field(
        default_factory=lambda: {"input_tokens": 0, "output_tokens": 0}
    )

    async def ainvoke(self, messages: list[BaseMessage], **_: Any) -> AIMessage:
        prompt = flatten_messages(messages)
        cmd = build_command(prompt=prompt, binary=self.binary, model=self.model, effort=self.effort)

        executor = self.executor or _real_executor
        try:
            result = await asyncio.wait_for(executor(cmd), timeout=self.timeout_s)
        except TimeoutError as exc:
            msg = f"copilot CLI timed out after {self.timeout_s}s"
            raise RuntimeError(msg) from exc

        self.last_duration_ms = result.duration_ms

        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            msg = f"copilot CLI failed (exit {result.returncode}): {err[:500]}"
            raise RuntimeError(msg)

        text = result.stdout.strip()
        return AIMessage(
            content=text,
            id=f"copilot-{int(time.time() * 1000)}",
            # Copilot CLI doesn't report token counts; expose duration via a
            # response_metadata channel so telemetry can pick it up.
            response_metadata={
                "model": self.model or "default",
                "duration_ms": result.duration_ms,
            },
        )
