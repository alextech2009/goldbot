"""The third AI provider the original spec named (FR-AI-08): a key-based
Anthropic account, not a subscription/session login — unlike Claude Code
(ai/claude_code_client.py), which uses your signed-in `claude` CLI/SDK.

`generate_json` has the exact same contract as GeminiClient.generate_json
(ai/gemini_client.py): `(prompt, *, purpose, validate) -> dict | None`.
That's deliberate — it's a drop-in alternative for ai/trade_plan.py,
ai/briefing.py and ai/headline_analysis.py with no changes to them;
ai/router.py (CC-09) is what actually picks between providers.

`generate_json_with_search` (CC-12) is the odd one out: it adds Anthropic's
server-side web_search tool for the optional high-impact-news cross-check.
Claude Code's sandbox stays tool-free always (CC-04) — this is the only
place in the app any AI call can reach the open web, and only when the
Settings toggle for it is on.

Cost is computed from real `usage` token counts x a Settings-configurable
$/MTok rate, not a hardcoded number — Anthropic's published pricing changes
over time, so a stale constant would quietly drift from reality. Treat the
figure as an estimate, same as Claude Code's (ai/claude_code_client.py).
"""

import json
import time

from anthropic import Anthropic
from django.db.models import Sum
from django.utils import timezone

from ai.gemini_client import _strip_code_fences
from ai.models import AiCallLog

PROVIDER_NAME = "claude_api"
DEFAULT_MAX_OUTPUT_TOKENS = 1024
WEB_SEARCH_TOOL_TYPE = "web_search_20260318"


class ClaudeApiError(Exception):
    pass


class ClaudeApiRateLimitedError(ClaudeApiError):
    pass


class MonthlyBudgetExceededError(ClaudeApiError):
    pass


class ClaudeApiClient:
    def __init__(
        self, api_key: str, model: str, *,
        rate_limit_per_minute: int = 10, monthly_budget_usd: float = 4.0,
        input_price_per_mtok: float = 3.0, output_price_per_mtok: float = 15.0,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ):
        if not api_key:
            raise ClaudeApiError("No Anthropic API key configured.")
        self.model = model
        self.rate_limit_per_minute = rate_limit_per_minute
        self.monthly_budget_usd = monthly_budget_usd
        self.input_price_per_mtok = input_price_per_mtok
        self.output_price_per_mtok = output_price_per_mtok
        self.max_output_tokens = max_output_tokens
        self._client = Anthropic(api_key=api_key)

    def _check_budget(self):
        now = timezone.now()
        one_minute_ago = now - timezone.timedelta(minutes=1)
        recent = AiCallLog.objects.filter(provider=PROVIDER_NAME, created_at__gte=one_minute_ago).count()
        if recent >= self.rate_limit_per_minute:
            raise ClaudeApiRateLimitedError(f"Rate limit of {self.rate_limit_per_minute} calls/minute reached.")

        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        spent = AiCallLog.objects.filter(
            provider=PROVIDER_NAME, created_at__gte=month_start,
        ).aggregate(total=Sum("cost_usd"))["total"] or 0.0
        if spent >= self.monthly_budget_usd:
            raise MonthlyBudgetExceededError(
                f"Monthly budget of ${self.monthly_budget_usd:.2f} reached "
                f"(${spent:.2f} spent so far this month)."
            )

    def _cost_usd(self, usage) -> float:
        return (
            usage.input_tokens / 1_000_000 * self.input_price_per_mtok
            + usage.output_tokens / 1_000_000 * self.output_price_per_mtok
        )

    def _call(self, prompt: str, *, purpose: str, tools: list | None = None):
        self._check_budget()
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=self.max_output_tokens,
                messages=[{"role": "user", "content": prompt}],
                tools=tools or [],
            )
        except Exception as exc:
            AiCallLog.objects.create(purpose=purpose, provider=PROVIDER_NAME, success=False, error=str(exc)[:300])
            raise ClaudeApiError(f"Claude API call failed: {exc}") from exc

        cost_usd = self._cost_usd(response.usage)
        AiCallLog.objects.create(
            purpose=purpose, provider=PROVIDER_NAME, success=True, cost_usd=cost_usd,
            tokens_input=response.usage.input_tokens, tokens_output=response.usage.output_tokens,
        )
        return response

    @staticmethod
    def _text_of(response) -> str:
        return "".join(block.text for block in response.content if block.type == "text")

    @staticmethod
    def _sources_of(response, max_sources: int) -> list[dict]:
        sources = []
        for block in response.content:
            if block.type != "web_search_tool_result" or not isinstance(block.content, list):
                continue
            for item in block.content:
                if getattr(item, "type", None) == "web_search_result":
                    sources.append({"title": item.title, "url": item.url})
        return sources[:max_sources]

    def generate_json(self, prompt: str, *, purpose: str, validate) -> dict | None:
        """Same retry-once-then-None contract as GeminiClient.generate_json."""
        for attempt in range(2):
            try:
                response = self._call(prompt, purpose=purpose)
                data = json.loads(_strip_code_fences(self._text_of(response)))
                if validate(data):
                    return data
            except (ClaudeApiError, ValueError, TypeError):
                pass
            if attempt == 0:
                time.sleep(0.2)
        return None

    def generate_json_with_search(self, prompt: str, *, purpose: str, validate, max_sources: int = 3) -> dict | None:
        """CC-12: the same contract, plus Anthropic's server-side web_search
        tool. On success, returns the validated data with a "sources" key
        added (never overwriting a model key of that name — none of this
        app's schemas use it). Degrades to no sources, never an error, if
        the response has none.
        """
        tools = [{"type": WEB_SEARCH_TOOL_TYPE, "name": "web_search", "max_uses": max_sources}]
        for attempt in range(2):
            try:
                response = self._call(prompt, purpose=purpose, tools=tools)
                data = json.loads(_strip_code_fences(self._text_of(response)))
                if validate(data):
                    return {**data, "sources": self._sources_of(response, max_sources)}
            except (ClaudeApiError, ValueError, TypeError):
                pass
            if attempt == 0:
                time.sleep(0.2)
        return None


def get_configured_claude_api_client(model: str, *, api_key=None, **kwargs) -> "ClaudeApiClient | None":
    """None if no Anthropic API key is configured — callers treat that the
    same as any other provider being unavailable (skip to the next one).
    """
    from core.secrets_store import get_secret
    from core.settings_store import get_setting

    api_key = api_key if api_key is not None else get_secret("ai_claude_api_key")
    if not api_key:
        return None
    try:
        return ClaudeApiClient(
            api_key, model,
            rate_limit_per_minute=get_setting("ai_claude_api_rate_limit_per_minute"),
            monthly_budget_usd=get_setting("ai_claude_api_monthly_budget_usd"),
            input_price_per_mtok=get_setting("ai_claude_api_input_price_per_mtok"),
            output_price_per_mtok=get_setting("ai_claude_api_output_price_per_mtok"),
            **kwargs,
        )
    except ClaudeApiError:
        return None
