import sys
from unittest.mock import Mock

import pytest

from ai.skill_manager import (
    default_skill_text,
    ensure_sandbox,
    is_default,
    read_skill,
    reset_to_default,
    skill_path,
    write_skill,
)
from ai.skill_manager import test_skill as run_skill_test


@pytest.fixture(autouse=True)
def _sandbox_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("ai.skill_manager.get_claude_sandbox_dir", lambda: tmp_path)


@pytest.mark.django_db
class TestSkillTextRoundTrip:
    def test_read_skill_defaults_when_nothing_saved(self):
        assert is_default(read_skill())

    def test_write_then_read_round_trips(self):
        write_skill("custom instructions here")
        assert read_skill() == "custom instructions here"
        assert not is_default(read_skill())

    def test_reset_to_default_restores_template(self):
        write_skill("custom instructions here")
        reset_to_default()
        assert read_skill() == default_skill_text()


@pytest.mark.django_db
class TestEnsureSandbox:
    def test_writes_default_skill_on_first_call(self, tmp_path):
        ensure_sandbox()
        path = skill_path()
        assert path.exists()
        assert path.read_text(encoding="utf-8") == default_skill_text()

    def test_writes_edited_skill_text(self):
        write_skill("edited skill text")
        ensure_sandbox()
        assert skill_path().read_text(encoding="utf-8") == "edited skill text"

    def test_returns_the_sandbox_dir(self, tmp_path):
        assert ensure_sandbox() == tmp_path

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits only apply off Windows")
    def test_skill_file_lives_under_claude_skills_market_analyst(self, tmp_path):
        ensure_sandbox()
        assert skill_path() == tmp_path / ".claude" / "skills" / "market-analyst" / "SKILL.md"


class TestTestSkill:
    def test_calls_client_with_sample_package_and_schema(self):
        client = Mock()
        client.call.return_value = {"bias": "bullish", "confidence_pct": 70, "reason": "ok"}
        result = run_skill_test(client)
        assert result == {"bias": "bullish", "confidence_pct": 70, "reason": "ok"}
        _, kwargs = client.call.call_args
        assert kwargs["purpose"] == "claude_code_test"
        assert callable(kwargs["validate"])

    def test_validate_rejects_bad_bias(self):
        client = Mock()
        client.call.side_effect = lambda data, *, purpose, json_schema, validate: (
            {"a": 1} if validate({"bias": "sideways", "confidence_pct": 50, "reason": "x"}) else None
        )
        assert run_skill_test(client) is None

    def test_validate_rejects_out_of_range_confidence(self):
        client = Mock()
        client.call.side_effect = lambda data, *, purpose, json_schema, validate: (
            {"a": 1} if validate({"bias": "bullish", "confidence_pct": 150, "reason": "x"}) else None
        )
        assert run_skill_test(client) is None
