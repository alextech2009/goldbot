"""One client module for every Gemini call (FR-AI-01): rate limiting,
retries, timeouts and call counting all live here so nothing else talks to
the Gemini API directly. JSON-mode responses are handled by `generate_json`
(FR-AI-02): invalid JSON gets one retry, then None — callers must treat
that as neutral/no-trade, never as a reason to invent an answer.
"""

import json
import time

from django.utils import timezone
from google import genai

from ai.models import AiCallLog
from core.secrets_store import get_secret
from core.settings_store import get_setting

REQUEST_TIMEOUT_MS = 15000


class AiClientError(Exception):
    pass


class RateLimitedError(AiClientError):
    pass


class DailyCapReachedError(AiClientError):
    pass


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)
    return text.strip()


class GeminiClient:
    def __init__(self, api_key: str, model: str, *, rate_limit_per_minute: int = 10, daily_call_cap: int = 200):
        if not api_key:
            raise AiClientError("No Gemini API key configured.")
        self.model = model
        self.rate_limit_per_minute = rate_limit_per_minute
        self.daily_call_cap = daily_call_cap
        self._client = genai.Client(api_key=api_key, http_options={"timeout": REQUEST_TIMEOUT_MS})

    def _check_budget(self, purpose: str):
        # CC-09: scoped to provider="gemini" so another provider's calls
        # (Claude Code/Claude API, same AiCallLog table since Phase 14/15)
        # never eat into Gemini's own rate limit or daily cap, or vice versa.
        now = timezone.now()
        one_minute_ago = now - timezone.timedelta(minutes=1)
        recent = AiCallLog.objects.filter(provider="gemini", created_at__gte=one_minute_ago).count()
        if recent >= self.rate_limit_per_minute:
            raise RateLimitedError(f"Rate limit of {self.rate_limit_per_minute} calls/minute reached.")

        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_count = AiCallLog.objects.filter(provider="gemini", created_at__gte=today_start).count()
        if today_count >= self.daily_call_cap:
            raise DailyCapReachedError(f"Daily call cap of {self.daily_call_cap} reached.")

    def _call(self, prompt: str, *, purpose: str, json_mode: bool) -> str:
        self._check_budget(purpose)
        config = {"response_mime_type": "application/json"} if json_mode else None
        try:
            response = self._client.models.generate_content(model=self.model, contents=prompt, config=config)
            text = response.text or ""
            usage = getattr(response, "usage_metadata", None)
            AiCallLog.objects.create(
                purpose=purpose, provider="gemini", success=True,
                tokens_input=getattr(usage, "prompt_token_count", None),
                tokens_output=getattr(usage, "candidates_token_count", None),
            )
            return text
        except Exception as exc:
            AiCallLog.objects.create(purpose=purpose, provider="gemini", success=False, error=str(exc)[:300])
            raise AiClientError(f"Gemini call failed: {exc}") from exc

    def generate_json(self, prompt: str, *, purpose: str, validate) -> dict | None:
        """Calls Gemini expecting strict JSON, validates with `validate(dict)
        -> bool`, retries once on any failure, else returns None (FR-AI-02).
        """
        for attempt in range(2):
            try:
                text = self._call(prompt, purpose=purpose, json_mode=True)
                data = json.loads(_strip_code_fences(text))
                if validate(data):
                    return data
            except (AiClientError, ValueError, TypeError):
                pass
            if attempt == 0:
                time.sleep(0.2)
        return None


def get_configured_client() -> "GeminiClient | None":
    """None if no Gemini API key is configured yet — callers treat that the
    same as any other AI failure (skip, don't block trading on it).
    """
    api_key = get_secret("ai_gemini_api_key")
    if not api_key:
        return None
    try:
        return GeminiClient(
            api_key, get_setting("ai_gemini_model"),
            rate_limit_per_minute=get_setting("ai_rate_limit_per_minute"),
            daily_call_cap=get_setting("ai_daily_call_cap"),
        )
    except AiClientError:
        return None
