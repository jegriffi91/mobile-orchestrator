"""Tests for the GitHub Copilot CLI backend adapter.

We never spawn a real ``copilot`` process — the model takes an ``executor``
parameter that tests inject. Production code uses the default executor which
calls ``asyncio.create_subprocess_exec``.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from mobile_orchestrator.copilot_backend import (
    CopilotCLIChatModel,
    CopilotResult,
    build_command,
    flatten_messages,
)

# ---- flatten_messages -----------------------------------------------------------------------


def test_flatten_wraps_system_with_xml_tags() -> None:
    out = flatten_messages([SystemMessage(content="you are X"), HumanMessage(content="hi")])
    assert "<system>" in out and "</system>" in out
    assert "you are X" in out
    assert out.endswith("hi")


def test_flatten_handles_cache_control_block_list() -> None:
    """The Coder's S3 cache_control wraps content as a list of block dicts.
    The Copilot backend should extract the plain text and drop the directive."""
    blocks = [{"type": "text", "text": "system body", "cache_control": {"type": "ephemeral"}}]
    out = flatten_messages([SystemMessage(content=blocks), HumanMessage(content="user body")])
    assert "system body" in out
    assert "cache_control" not in out  # the directive is dropped
    assert "ephemeral" not in out


def test_flatten_preserves_order() -> None:
    out = flatten_messages(
        [
            SystemMessage(content="rules"),
            HumanMessage(content="part 1"),
            HumanMessage(content="part 2"),
        ]
    )
    assert out.index("rules") < out.index("part 1") < out.index("part 2")


# ---- build_command --------------------------------------------------------------------------


def test_build_command_has_required_flags() -> None:
    cmd = build_command(prompt="hello", effort="low")
    assert cmd[0] == "copilot"
    assert "-p" in cmd
    p_idx = cmd.index("-p")
    assert cmd[p_idx + 1] == "hello"
    for required in (
        "--silent",
        "--allow-all-tools",
        "--no-color",
        "--no-custom-instructions",
        "--no-auto-update",
        "--no-remote",
        "--no-bash-env",
        "--disable-builtin-mcps",
        "--disallow-temp-dir",
    ):
        assert required in cmd, f"missing required defensive flag: {required}"


def test_build_command_honors_effort() -> None:
    cmd = build_command(prompt="x", effort="high")
    e_idx = cmd.index("--effort")
    assert cmd[e_idx + 1] == "high"


def test_build_command_omits_model_when_empty() -> None:
    cmd = build_command(prompt="x")
    assert "--model" not in cmd


def test_build_command_includes_model_when_set() -> None:
    cmd = build_command(prompt="x", model="gpt-5.2")
    m_idx = cmd.index("--model")
    assert cmd[m_idx + 1] == "gpt-5.2"


def test_build_command_honors_binary_path() -> None:
    cmd = build_command(prompt="x", binary="/usr/local/bin/copilot")
    assert cmd[0] == "/usr/local/bin/copilot"


# ---- CopilotCLIChatModel.ainvoke ------------------------------------------------------------


def _fake_executor(
    *, returncode: int = 0, stdout: str = "", stderr: str = "", duration_ms: int = 100
):
    """Return an executor closure that records the cmd it was called with."""
    captured: dict = {}

    async def executor(cmd: Sequence[str]) -> CopilotResult:
        captured["cmd"] = list(cmd)
        return CopilotResult(
            returncode=returncode, stdout=stdout, stderr=stderr, duration_ms=duration_ms
        )

    executor.captured = captured  # type: ignore[attr-defined]
    return executor


@pytest.mark.asyncio
async def test_ainvoke_returns_aimessage_with_stdout_content() -> None:
    exec_fn = _fake_executor(stdout="logic\n")
    model = CopilotCLIChatModel(executor=exec_fn)
    response = await model.ainvoke([HumanMessage(content="categorize this")])
    assert response.content == "logic"
    assert response.id.startswith("copilot-")


@pytest.mark.asyncio
async def test_ainvoke_records_duration() -> None:
    exec_fn = _fake_executor(stdout="ok", duration_ms=2345)
    model = CopilotCLIChatModel(executor=exec_fn)
    await model.ainvoke([HumanMessage(content="x")])
    assert model.last_duration_ms == 2345


@pytest.mark.asyncio
async def test_ainvoke_raises_on_nonzero_exit() -> None:
    exec_fn = _fake_executor(returncode=1, stderr="auth required")
    model = CopilotCLIChatModel(executor=exec_fn)
    with pytest.raises(RuntimeError, match="exit 1"):
        await model.ainvoke([HumanMessage(content="x")])


@pytest.mark.asyncio
async def test_ainvoke_raises_on_timeout() -> None:
    import asyncio

    async def slow_executor(_cmd: Sequence[str]) -> CopilotResult:
        await asyncio.sleep(10)  # longer than the model's timeout below
        return CopilotResult(0, "", "", 0)

    model = CopilotCLIChatModel(executor=slow_executor, timeout_s=0.05)
    with pytest.raises(RuntimeError, match="timed out"):
        await model.ainvoke([HumanMessage(content="x")])


@pytest.mark.asyncio
async def test_ainvoke_passes_prompt_to_executor() -> None:
    exec_fn = _fake_executor(stdout="ok")
    model = CopilotCLIChatModel(executor=exec_fn)
    await model.ainvoke(
        [SystemMessage(content="rules"), HumanMessage(content="here is the ticket")]
    )
    cmd = exec_fn.captured["cmd"]  # type: ignore[attr-defined]
    p_idx = cmd.index("-p")
    prompt = cmd[p_idx + 1]
    assert "<system>\nrules" in prompt
    assert "here is the ticket" in prompt


@pytest.mark.asyncio
async def test_ainvoke_response_metadata_includes_model_and_duration() -> None:
    exec_fn = _fake_executor(stdout="ok", duration_ms=999)
    model = CopilotCLIChatModel(model="gpt-5.2", executor=exec_fn)
    response = await model.ainvoke([HumanMessage(content="x")])
    assert response.response_metadata["model"] == "gpt-5.2"
    assert response.response_metadata["duration_ms"] == 999
