import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from ai.claude_code_client import (
    ClaudeCodeClient,
    ClaudeCodeUsageLimitedError,
    detection_status,
    find_claude_executable,
    get_configured_claude_code_client,
)
from ai.models import AiCallLog

SCHEMA = {"type": "object", "properties": {"a": {"type": "number"}}, "required": ["a"]}


def _validate(d):
    return isinstance(d, dict) and d.get("a") == 1


def _completed(stdout: str, returncode: int = 0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


def _success_payload(**extra):
    base = {
        "is_error": False, "result": "", "total_cost_usd": 0.01,
        "usage": {"input_tokens": 10, "output_tokens": 5},
        "structured_output": {"a": 1},
    }
    base.update(extra)
    return json.dumps(base)


class TestFindAndDetect:
    def test_find_uses_shutil_which_first(self, tmp_path):
        with patch("ai.claude_code_client.shutil.which", return_value="/usr/bin/claude"):
            assert find_claude_executable() == "/usr/bin/claude"

    def test_find_falls_back_to_common_paths(self):
        with (
            patch("ai.claude_code_client.shutil.which", return_value=None),
            patch("ai.claude_code_client._COMMON_INSTALL_PATHS", ["/nope/claude", "/also/nope"]),
        ):
            assert find_claude_executable() is None

    def test_detection_not_found(self):
        with patch("ai.claude_code_client.find_claude_executable", return_value=None):
            status = detection_status()
        assert status["found"] is False and "not found" in status["fix_it"].lower() or "install" in status["fix_it"].lower()

    def test_detection_found_not_signed_in(self):
        with (
            patch("ai.claude_code_client.find_claude_executable", return_value="/usr/bin/claude"),
            patch("ai.claude_code_client._credentials_path", return_value=Path("/nonexistent/.claude.json")),
        ):
            status = detection_status()
        assert status["found"] is True and status["likely_signed_in"] is False

    def test_detection_found_and_likely_signed_in(self, tmp_path):
        cred = tmp_path / ".claude.json"
        cred.write_text("{}")
        with (
            patch("ai.claude_code_client.find_claude_executable", return_value="/usr/bin/claude"),
            patch("ai.claude_code_client._credentials_path", return_value=cred),
        ):
            status = detection_status()
        assert status == {"found": True, "path": "/usr/bin/claude", "likely_signed_in": True, "fix_it": ""}


@pytest.mark.django_db
class TestClaudeCodeClientCall:
    def _client(self, tmp_path):
        return ClaudeCodeClient("claude", tmp_path, model="sonnet", timeout_seconds=5)

    def test_successful_call_returns_data_with_meta(self, tmp_path):
        with patch("ai.claude_code_client.subprocess.run", return_value=_completed(_success_payload())):
            result = self._client(tmp_path).call({"x": 1}, purpose="trade_plan", json_schema=SCHEMA, validate=_validate)
        assert result["a"] == 1
        assert result["cost_usd"] == 0.01
        assert "latency_ms" in result
        log = AiCallLog.objects.get()
        assert log.provider == "claude_code" and log.success and log.tokens_input == 10

    def test_is_error_true_returns_none(self, tmp_path):
        payload = json.dumps({"is_error": True, "result": "model unavailable", "total_cost_usd": 0})
        with patch("ai.claude_code_client.subprocess.run", return_value=_completed(payload, returncode=1)):
            result = self._client(tmp_path).call({}, purpose="trade_plan", json_schema=SCHEMA, validate=_validate)
        assert result is None
        assert AiCallLog.objects.get().success is False

    def test_missing_structured_output_returns_none(self, tmp_path):
        payload = json.dumps({"is_error": False, "result": "", "total_cost_usd": 0})
        with patch("ai.claude_code_client.subprocess.run", return_value=_completed(payload)):
            result = self._client(tmp_path).call({}, purpose="trade_plan", json_schema=SCHEMA, validate=_validate)
        assert result is None

    def test_non_json_stdout_returns_none(self, tmp_path):
        with patch("ai.claude_code_client.subprocess.run", return_value=_completed("not json at all")):
            result = self._client(tmp_path).call({}, purpose="trade_plan", json_schema=SCHEMA, validate=_validate)
        assert result is None

    def test_failed_validation_returns_none(self, tmp_path):
        with patch("ai.claude_code_client.subprocess.run", return_value=_completed(_success_payload())):
            result = self._client(tmp_path).call({}, purpose="trade_plan", json_schema=SCHEMA, validate=lambda d: False)
        assert result is None
        log = AiCallLog.objects.get()
        assert "validation" in log.error.lower()

    def test_timeout_returns_none(self, tmp_path):
        with patch("ai.claude_code_client.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="claude", timeout=5)):
            result = self._client(tmp_path).call({}, purpose="trade_plan", json_schema=SCHEMA, validate=_validate)
        assert result is None
        assert "timed out" in AiCallLog.objects.get().error.lower()

    def test_usage_limit_wording_raises(self, tmp_path):
        payload = json.dumps({"is_error": True, "result": "You have reached your usage limit for this plan.", "total_cost_usd": 0})
        with (
            patch("ai.claude_code_client.subprocess.run", return_value=_completed(payload, returncode=1)),
            pytest.raises(ClaudeCodeUsageLimitedError),
        ):
            self._client(tmp_path).call({}, purpose="trade_plan", json_schema=SCHEMA, validate=_validate)

    def test_ordinary_error_does_not_raise(self, tmp_path):
        payload = json.dumps({"is_error": True, "result": "There's an issue with the selected model.", "total_cost_usd": 0})
        with patch("ai.claude_code_client.subprocess.run", return_value=_completed(payload, returncode=1)):
            result = self._client(tmp_path).call({}, purpose="trade_plan", json_schema=SCHEMA, validate=_validate)
        assert result is None

    def test_sends_market_analyst_prefix_and_sandbox_cwd(self, tmp_path):
        mock_run = Mock(return_value=_completed(_success_payload()))
        with patch("ai.claude_code_client.subprocess.run", mock_run):
            self._client(tmp_path).call({"x": 1}, purpose="trade_plan", json_schema=SCHEMA, validate=_validate)
        _, kwargs = mock_run.call_args
        assert kwargs["input"].startswith("/market-analyst ")
        assert kwargs["cwd"] == str(tmp_path)
        args = mock_run.call_args.args[0]
        assert "--tools" in args and args[args.index("--tools") + 1] == ""
        assert "--setting-sources" in args and args[args.index("--setting-sources") + 1] == "project"


class TestGetConfiguredClient:
    def test_cli_not_found_gives_fix_it_message(self):
        with patch("ai.claude_code_client.find_claude_executable", return_value=None):
            client, error = get_configured_claude_code_client("cli", model="sonnet", timeout_seconds=30)
        assert client is None and error

    def test_sdk_not_installed_gives_clear_message(self):
        with patch("ai.claude_code_client._sdk_available", return_value=False):
            client, error = get_configured_claude_code_client("sdk", model="sonnet", timeout_seconds=30)
        assert client is None and "isn't installed" in error.lower()

    def test_cli_found_returns_a_client(self, tmp_path):
        with (
            patch("ai.claude_code_client.find_claude_executable", return_value="/usr/bin/claude"),
            patch("ai.claude_code_client.ensure_sandbox", return_value=tmp_path, create=True),
            patch("ai.skill_manager.ensure_sandbox", return_value=tmp_path),
        ):
            client, error = get_configured_claude_code_client("cli", model="sonnet", timeout_seconds=30)
        assert isinstance(client, ClaudeCodeClient) and error == ""


@pytest.mark.skipif(shutil.which("claude") is None, reason="claude CLI is not installed on this machine")
@pytest.mark.django_db
def test_real_claude_code_call_follows_the_skill(tmp_path):
    """A genuine, unmocked `claude -p` call: proves the sandbox/--tools ""/
    --setting-sources project/--json-schema combination actually works end
    to end, not just against a mocked subprocess. Skips wherever `claude`
    isn't installed (same convention mt5/tests/test_contract.py uses for
    "no EA is connected").
    """
    skill_dir = tmp_path / ".claude" / "skills" / "market-analyst"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: market-analyst\ndescription: test\n---\n\n"
        "You are given JSON with a \"trend\" field. If trend is \"down\", reply "
        "with bias \"bearish\" and confidence_pct above 60. Reply with ONLY the JSON."
    )
    client = ClaudeCodeClient(shutil.which("claude"), tmp_path, model="sonnet", timeout_seconds=60)
    schema = {
        "type": "object",
        "properties": {"bias": {"type": "string"}, "confidence_pct": {"type": "number"}, "reason": {"type": "string"}},
        "required": ["bias", "confidence_pct", "reason"],
    }
    result = client.call(
        {"trend": "down", "note": "automated test, not real market data"},
        purpose="trade_plan", json_schema=schema,
        validate=lambda d: d.get("bias") in ("bullish", "bearish", "neutral"),
    )
    assert result is not None
    assert result["bias"] == "bearish"
    assert result["confidence_pct"] > 60
