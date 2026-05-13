"""Pydantic-settings-backed configuration.

All env-driven knobs live here. Models, iteration budgets, paths, MCP endpoints —
nothing magical at module import time, settings are resolved at runtime via
``get_settings()`` which is cached for the process lifetime.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process-wide configuration. Override via env or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- LLM backend ----
    # 'anthropic' uses ChatAnthropic with an ANTHROPIC_API_KEY (original v1 path).
    # 'copilot' shells to the GitHub Copilot CLI binary via subprocess — no API key
    # needed, auth piggybacks on the user's `gh` / `copilot login` session.
    llm_backend: Literal["anthropic", "copilot"] = "anthropic"

    # ---- Anthropic backend ----
    anthropic_api_key: SecretStr = Field(
        default=SecretStr(""), description="Anthropic API key (SecretStr-wrapped)"
    )
    coder_model: Literal["sonnet", "opus"] = Field(
        default="sonnet",
        description="Coder model preference. 'sonnet' = sonnet-4-6 (cost); 'opus' = opus-4-7.",
    )
    router_model_id: str = "claude-haiku-4-5-20251001"
    sonnet_model_id: str = "claude-sonnet-4-6"
    opus_model_id: str = "claude-opus-4-7"

    # ---- Copilot CLI backend ----
    copilot_binary: str = Field(
        default="copilot", description="Path or name of the Copilot CLI binary."
    )
    # Empty model strings → let Copilot pick its default. Override per-org if needed.
    copilot_router_model: str = ""
    copilot_coder_model: str = ""
    # Reasoning effort levels map to cost/quality tiers without hard-coding model ids.
    copilot_router_effort: Literal["low", "medium", "high", "xhigh"] = "low"
    copilot_coder_effort: Literal["low", "medium", "high", "xhigh"] = "medium"
    copilot_timeout_s: float = 180.0

    # ---- Loop budget + oscillation ----
    max_iterations: int = 5
    stuck_threshold: int = 2
    # Maximum times the test_writer can re-draft on engineer rejection before
    # bailing to human_intervention. Separate from max_iterations (which gates
    # the post-impl loop).
    test_writer_max_iterations: int = 3

    # ---- Atlassian / Figma ----
    jira_url: str = ""
    jira_api_token: SecretStr = SecretStr("")
    jira_user_email: str = ""
    figma_token: SecretStr = SecretStr("")

    # ---- Mobile Automator HTTP bridge ----
    mobile_automator_url: str = "http://127.0.0.1:3000/message"

    # ---- iOS GraphRAG ----
    ios_graphrag_server: str = ""
    ios_graphrag_db_path: str = ""

    # ---- Repo / worktree ----
    canonical_repo_path: str = ""
    worktree_root: str = ""

    # ---- Persistence + artifacts ----
    checkpoint_backend: Literal["memory", "sqlite"] = "memory"
    checkpoint_db: str = "./.checkpoints/mobile_orchestrator.db"
    artifact_dir: str = "./.artifacts"

    # ---- iOS build defaults ----
    ios_scheme: str = ""
    ios_workspace_relative: str = ""
    ios_configuration: str = "Debug"

    @property
    def coder_model_id(self) -> str:
        return self.opus_model_id if self.coder_model == "opus" else self.sonnet_model_id

    @property
    def artifact_dir_path(self) -> Path:
        return Path(self.artifact_dir).expanduser().resolve()

    @property
    def worktree_root_path(self) -> Path:
        if self.worktree_root:
            return Path(self.worktree_root).expanduser().resolve()
        return self.artifact_dir_path / "worktrees"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings accessor. Reset the cache only in tests."""
    return Settings()
