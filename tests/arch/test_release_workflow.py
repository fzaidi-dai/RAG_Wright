"""ADR-0123 (GR-5): the release workflow never falls back to GITHUB_TOKEN. A Release created with it does not trigger
publish.yml, so the version would silently miss PyPI; a missing RELEASE_PLEASE_TOKEN must fail the run instead."""
from __future__ import annotations

from pathlib import Path

_WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "release-please.yml"


def test_release_please_uses_only_the_pat_and_fails_without_it():
    text = _WORKFLOW.read_text(encoding="utf-8")
    assert "secrets.GITHUB_TOKEN" not in text
    assert "token: ${{ secrets.RELEASE_PLEASE_TOKEN }}" in text
    check, action = text.index("Require RELEASE_PLEASE_TOKEN"), text.index("googleapis/release-please-action")
    assert check < action and "exit 1" in text[check:action]
