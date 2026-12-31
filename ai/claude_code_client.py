"""CC-01 to CC-05: Claude Code as an AI provider, using the user's own
signed-in `claude` login rather than an API key. Two connection methods
(CC-02): the CLI (`claude -p`, built first) and, if the optional
`claude-agent-sdk` package is installed, the Python Agent SDK. Both give
the same `.call()` shape so the rest of the app (Phase 15's task routing)
won't care which one answered — mirrors the contract
`ai.gemini_client.GeminiClient.generate_json` already gives its callers:
return the parsed dict, or None on any failure, never raise for an
ordinary "the model didn't answer usably" case.

CC-04's sandbox: every call runs from a dedicated, empty working folder
(ai.skill_manager.sandbox_dir()) with --tools "" (no tools at all) and
--setting-sources project (only that folder's own .claude/ loads — not
this machine's real ~/.claude user config), so the model can see only the
market-analyst skill and the small data package sent on stdin.
"""

import json
import logging
import shutil
import subprocess
import time
from pathlib import Path

from ai.models import AiCallLog

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 120
PROVIDER_NAME = "claude_code"

# Best-effort extra install locations, beyond PATH, checked in order.
_COMMON_INSTALL_PATHS = [
    "/usr/local/bin/claude",
    "/opt/homebrew/bin/claude",
    str(Path.home() / ".claude" / "local" / "claude"),
    str(Path.home() / ".local" / "bin" / "claude"),
]

# Claude Code's own local credentials file — its presence is the only
# practical signal of "signed in" available without spending a real call
# (there's no documented `claude whoami`/auth-status flag).
_CREDENTIALS_FILENAME = ".claude.json"

_USAGE_LIMIT_PHRASES = ("usage limit", "rate limit", "usage cap", "plan limit")


class ClaudeCodeError(Exception):
    pass


class ClaudeCodeUsageLimitedError(ClaudeCodeError):
    """Raised when Claude Code's own error text reads like a usage/rate
    limit rather than an ordinary failure (CC-05). Carries whatever text
    Claude Code gave — never an invented reset time.
    """


def find_claude_executable() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    for candidate in _COMMON_INSTALL_PATHS:
        if Path(candidate).exists():
            return candidate
    return None


def _credentials_path() -> Path:
    return Path.home() / _CREDENTIALS_FILENAME


def detection_status() -> dict:
    """CC-03: "Found / signed in / not signed in" plus plain-English
    fix-it text. "signed in" is a best-effort guess from the credentials
    file's presence, labelled as such — the real proof is the Test button.
    """
    path = find_claude_executable()
    if path is None:
        return {
            "found": False,
            "path": None,
            "likely_signed_in": False,
            "fix_it": "Claude Code wasn't found on this computer. Install it from https://claude.com/claude-code, then check again.",
        }
    likely_signed_in = _credentials_path().exists()
    if not likely_signed_in:
        return {
            "found": True,
            "path": path,
            "likely_signed_in": False,
            "fix_it": "Claude Code is installed but doesn't look signed in yet. Open a terminal, run `claude`, and sign in once — then check again.",
        }
    return {"found": True, "path": path, "likely_signed_in": True, "fix_it": ""}


def _is_usage_limited(text: str) -> bool:
    lowered = (text or "").lower()
    return any(phrase in lowered for phrase in _USAGE_LIMIT_PHRASES)


def _log_call(*, purpose: str, success: bool, error: str = "", cost_usd=None, tokens_input=None, tokens_output=None):
    AiCallLog.objects.create(
        purpose=purpose, provider=PROVIDER_NAME, success=success, error=error[:300],
        cost_usd=cost_usd, tokens_input=tokens_input, tokens_output=tokens_output,
    )


class ClaudeCodeClient:
    """CC-02(a): the CLI connection method."""

    def __init__(self, executable_path: str, sandbox_dir: Path, *, model: str = "sonnet",
                 timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS):
        self.executable_path = executable_path
        self.sandbox_dir = Path(sandbox_dir)
        self.model = model
        self.timeout_seconds = timeout_seconds

    def call(self, data_package: dict, *, purpose: str, json_schema: dict, validate) -> dict | None:
        """Sends `/market-analyst <data_package as JSON>` to the
        market-analyst skill and returns its validated structured_output,
        or None if the call failed in any way (bad exit code, timeout,
        is_error, missing/invalid structured_output, or failed validate()).
        Raises ClaudeCodeUsageLimitedError if the failure looks like a
        usage/rate limit (CC-05) — callers should treat that as "try the
        next provider until the limit resets", not an ordinary failure.
        """
        prompt = f"/market-analyst {json.dumps(data_package)}"
        args = [
            self.executable_path, "-p", "--output-format", "json",
            "--json-schema", json.dumps(json_schema),
            "--tools", "",
            "--permission-mode", "dontAsk",
            "--setting-sources", "project",
            "--model", self.model,
        ]
        started = time.monotonic()
        try:
            result = subprocess.run(
                args, input=prompt, cwd=str(self.sandbox_dir),
                capture_output=True, text=True, timeout=self.timeout_seconds, check=False,
            )
        except subprocess.TimeoutExpired:
            _log_call(purpose=purpose, success=False, error=f"Timed out after {self.timeout_seconds}s")
            logger.warning("Claude Code call for %s timed out after %ss", purpose, self.timeout_seconds)
            return None
        latency_ms = round((time.monotonic() - started) * 1000)

        try:
            payload = json.loads(result.stdout)
        except (ValueError, TypeError):
            _log_call(purpose=purpose, success=False, error=f"Non-JSON output (exit {result.returncode}): {result.stdout[:200]}")
            logger.warning("Claude Code call for %s gave non-JSON output", purpose)
            return None

        error_text = payload.get("result") or ""
        if result.returncode != 0 or payload.get("is_error") or "structured_output" not in payload:
            _log_call(
                purpose=purpose, success=False, error=error_text or f"exit code {result.returncode}",
                cost_usd=payload.get("total_cost_usd"),
            )
            if _is_usage_limited(error_text):
                raise ClaudeCodeUsageLimitedError(error_text)
            logger.warning("Claude Code call for %s failed: %s", purpose, error_text or result.returncode)
            return None

        data = payload["structured_output"]
        usage = payload.get("usage") or {}
        cost_usd = payload.get("total_cost_usd")
        tokens_input = usage.get("input_tokens")
        tokens_output = usage.get("output_tokens")
        if not validate(data):
            _log_call(purpose=purpose, success=False, error="Response failed schema validation", cost_usd=cost_usd,
                       tokens_input=tokens_input, tokens_output=tokens_output)
            logger.warning("Claude Code call for %s failed validation", purpose)
            return None

        _log_call(purpose=purpose, success=True, cost_usd=cost_usd, tokens_input=tokens_input, tokens_output=tokens_output)
        return {**data, "latency_ms": latency_ms, "cost_usd": cost_usd}


def _sdk_available() -> bool:
    try:
        import claude_agent_sdk  # noqa: F401
    except ImportError:
        return False
    return True


class ClaudeCodeSdkClient:
    """CC-02(b): the Python Agent SDK connection method, only usable if
    the optional `claude-agent-sdk` package is installed. Not installed in
    this project's own dev environment — "CLI first, then the SDK option"
    per the roadmap, so this stays a thin, best-effort wrapper rather than
    blocking the phase on a dependency nobody has yet.
    """

    def __init__(self, sandbox_dir: Path, *, model: str = "sonnet", timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS):
        if not _sdk_available():
            raise ClaudeCodeError("claude-agent-sdk is not installed.")
        self.sandbox_dir = Path(sandbox_dir)
        self.model = model
        self.timeout_seconds = timeout_seconds

    def call(self, data_package: dict, *, purpose: str, json_schema: dict, validate) -> dict | None:
        import anyio
        from claude_agent_sdk import ClaudeAgentOptions, query

        prompt = f"/market-analyst {json.dumps(data_package)}"
        options = ClaudeAgentOptions(
            cwd=str(self.sandbox_dir), model=self.model, max_turns=1, allowed_tools=[],
            setting_sources=["project"], permission_mode="dontAsk",
        )

        async def _run():
            chunks = []
            async for message in query(prompt=prompt, options=options):
                chunks.append(message)
            return chunks

        started = time.monotonic()
        try:
            messages = anyio.run(_run)
        except Exception as exc:
            _log_call(purpose=purpose, success=False, error=str(exc)[:300])
            if _is_usage_limited(str(exc)):
                raise ClaudeCodeUsageLimitedError(str(exc)) from exc
            logger.warning("Claude Code SDK call for %s failed: %s", purpose, exc)
            return None
        latency_ms = round((time.monotonic() - started) * 1000)

        text = "".join(getattr(m, "result", "") or "" for m in messages)
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            _log_call(purpose=purpose, success=False, error=f"Non-JSON SDK output: {text[:200]}")
            return None
        if not validate(data):
            _log_call(purpose=purpose, success=False, error="Response failed schema validation")
            return None
        _log_call(purpose=purpose, success=True)
        return {**data, "latency_ms": latency_ms, "cost_usd": None}


def get_configured_claude_code_client(method: str, *, model: str, timeout_seconds: int):
    """Returns (client, error_message). `client` is None with a plain-
    English reason if the chosen method's prerequisite isn't met (not
    found, not installed) — callers show that reason rather than crash.
    """
    from ai.skill_manager import ensure_sandbox

    if method == "sdk":
        if not _sdk_available():
            return None, "The Python Agent SDK (claude-agent-sdk) isn't installed yet. Install it, or switch to CLI."
        sandbox_dir = ensure_sandbox()
        return ClaudeCodeSdkClient(sandbox_dir, model=model, timeout_seconds=timeout_seconds), ""

    executable_path = find_claude_executable()
    if executable_path is None:
        return None, detection_status()["fix_it"]
    sandbox_dir = ensure_sandbox()
    return ClaudeCodeClient(executable_path, sandbox_dir, model=model, timeout_seconds=timeout_seconds), ""
