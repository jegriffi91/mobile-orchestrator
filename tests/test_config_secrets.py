"""S8: credentials must be SecretStr so accidental repr / log / dump doesn't leak them.

We can't prevent every leak vector, but pydantic's ``SecretStr`` covers the common
ones: ``repr``, ``model_dump`` defaults, and JSON serialization all redact.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr

from mobile_orchestrator.config import Settings, get_settings


def _make(env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> Settings:
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    return get_settings()


def test_anthropic_api_key_is_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _make({"ANTHROPIC_API_KEY": "sk-ant-secret-token-12345"}, monkeypatch)
    assert isinstance(settings.anthropic_api_key, SecretStr)
    assert "sk-ant-secret-token-12345" not in repr(settings)
    assert "sk-ant-secret-token-12345" not in str(settings)
    assert settings.anthropic_api_key.get_secret_value() == "sk-ant-secret-token-12345"


def test_jira_token_is_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _make({"JIRA_API_TOKEN": "atlassian-token-abc-xyz"}, monkeypatch)
    assert isinstance(settings.jira_api_token, SecretStr)
    assert "atlassian-token-abc-xyz" not in repr(settings)
    assert settings.jira_api_token.get_secret_value() == "atlassian-token-abc-xyz"


def test_figma_token_is_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _make({"FIGMA_TOKEN": "figd_token_xyz_1234"}, monkeypatch)
    assert isinstance(settings.figma_token, SecretStr)
    assert "figd_token_xyz_1234" not in repr(settings)


def test_model_dump_redacts_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    """``model_dump()`` (used by some logging utilities) defaults to redacting
    SecretStr values."""
    settings = _make(
        {
            "ANTHROPIC_API_KEY": "sk-ant-PRIVATE",
            "JIRA_API_TOKEN": "JIRA-PRIVATE",
            "FIGMA_TOKEN": "FIGMA-PRIVATE",
        },
        monkeypatch,
    )
    dumped = repr(settings.model_dump())
    assert "sk-ant-PRIVATE" not in dumped
    assert "JIRA-PRIVATE" not in dumped
    assert "FIGMA-PRIVATE" not in dumped


def test_empty_secret_is_falsy(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An unset credential should still be addressable without ``None`` errors.

    Runs in a tmp cwd so it ignores any on-disk ``.env`` (which ``setup.sh``
    creates from ``.env.example`` with placeholder values).
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    settings = get_settings()
    # Default is empty string wrapped in SecretStr.
    assert settings.anthropic_api_key.get_secret_value() == ""
