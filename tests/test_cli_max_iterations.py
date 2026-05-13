"""S4: ``--max-iterations`` was a dead CLI flag — written to the payload as
``_max_iterations_override`` but read by nobody. Now it overrides the runtime
iteration budget via the env so ``Settings.max_iterations`` reflects it.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator.__main__ import _apply_iteration_override
from mobile_orchestrator.config import get_settings


def test_default_max_iterations_is_5(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAX_ITERATIONS", raising=False)
    get_settings.cache_clear()
    assert get_settings().max_iterations == 5


def test_cli_override_propagates_to_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the CLI passes ``--max-iterations 3``, the helper sets the env
    var so any subsequent ``Settings`` read picks it up."""
    monkeypatch.delenv("MAX_ITERATIONS", raising=False)
    _apply_iteration_override(3)
    assert get_settings().max_iterations == 3


def test_cli_override_none_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAX_ITERATIONS", raising=False)
    _apply_iteration_override(None)
    assert get_settings().max_iterations == 5


def test_cli_override_rejects_non_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAX_ITERATIONS", raising=False)
    with pytest.raises(ValueError, match="positive"):
        _apply_iteration_override(0)
    with pytest.raises(ValueError, match="positive"):
        _apply_iteration_override(-3)
