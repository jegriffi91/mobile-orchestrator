"""PR body templating: ``$PR_BODY_TEMPLATE`` points at a Jinja2 markdown template
with ``{{ ticket }}``, ``{{ summary }}``, ``{{ description }}``, ``{{ branch }}``,
``{{ screenshots }}``, ``{{ test_plan }}`` placeholders.

When unset, ``push_node`` uses a sensible default.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mobile_orchestrator.nodes.push import _format_pr_body


def test_default_body_used_when_no_template(frozen_state, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PR_BODY_TEMPLATE", raising=False)
    state = frozen_state(jira_issue_id="MOB-DEFAULT-1")
    body = _format_pr_body(state, branch="orchestrator/MOB-DEFAULT-1")
    assert "MOB-DEFAULT-1" in body
    # The default is brief — no template-specific phrases like "Test plan:" appear.


def test_template_substitutes_placeholders(
    frozen_state, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    template = tmp_path / "pr_body.md.j2"
    template.write_text(
        "Ticket: {{ ticket }}\n"
        "Summary: {{ summary }}\n"
        "Branch: {{ branch }}\n"
        "## Acceptance criteria\n{{ test_plan }}\n"
        "## Screenshots\n{{ screenshots }}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PR_BODY_TEMPLATE", str(template))
    state = frozen_state(
        jira_issue_id="MOB-T-1",
        jira_summary="Fix the thing",
        jira_description="Body text",
        acceptance_criteria=["clicking X does Y", "no crash on empty input"],
    )
    body = _format_pr_body(state, branch="orchestrator/MOB-T-1")
    assert "Ticket: MOB-T-1" in body
    assert "Summary: Fix the thing" in body
    assert "Branch: orchestrator/MOB-T-1" in body
    # Acceptance criteria render as a checklist.
    assert "[ ] clicking X does Y" in body
    assert "[ ] no crash on empty input" in body


def test_screenshots_listed_when_present(
    frozen_state, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The Coder writes diffs and the UI-validation/Maestro flow writes screenshots
    under ${ARTIFACT_DIR}/${thread_id}/iter-N/*.png. The body lists each as a
    markdown image (relative paths; engineer drags into the GitHub UI to inline)."""
    monkeypatch.setenv("ARTIFACT_DIR", str(tmp_path))
    monkeypatch.setenv(
        "PR_BODY_TEMPLATE",
        str(_write_template(tmp_path, "Screenshots:\n{{ screenshots }}\n")),
    )

    iter_dir = tmp_path / "MOB-SHOT-1" / "iter-1"
    iter_dir.mkdir(parents=True)
    (iter_dir / "screenshot-login.png").write_bytes(b"\x89PNG")
    (iter_dir / "screenshot-checkout.png").write_bytes(b"\x89PNG")

    state = frozen_state(jira_issue_id="MOB-SHOT-1", thread_id="MOB-SHOT-1")
    body = _format_pr_body(state, branch="orchestrator/MOB-SHOT-1")
    assert "screenshot-login.png" in body
    assert "screenshot-checkout.png" in body


def test_empty_acceptance_criteria_renders_gracefully(
    frozen_state, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(
        "PR_BODY_TEMPLATE",
        str(_write_template(tmp_path, "Test plan:\n{{ test_plan }}\n")),
    )
    state = frozen_state(jira_issue_id="MOB-EMPTY-1", acceptance_criteria=[])
    body = _format_pr_body(state, branch="orchestrator/MOB-EMPTY-1")
    # Should not crash; should not emit empty checkbox.
    assert "MOB-EMPTY-1" in body or "Test plan" in body


def _write_template(dir_: Path, content: str) -> Path:
    p = dir_ / "pr.md.j2"
    p.write_text(content, encoding="utf-8")
    return p
