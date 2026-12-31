from unittest.mock import Mock, patch

import pytest

from ai.claude_api_client import (
    ClaudeApiClient,
    ClaudeApiError,
    MonthlyBudgetExceededError,
    get_configured_claude_api_client,
)
from ai.models import AiCallLog


def _make_client(mock_anthropic_client, **kwargs):
    with patch("ai.claude_api_client.Anthropic", return_value=mock_anthropic_client):
        return ClaudeApiClient("fake-key", "fake-model", **kwargs)


def _text_response(text, *, input_tokens=10, output_tokens=5):
    return Mock(
        usage=Mock(input_tokens=input_tokens, output_tokens=output_tokens),
        content=[Mock(type="text", text=text)],
    )


def _search_response(text, sources, *, input_tokens=10, output_tokens=5):
    search_items = [Mock(type="web_search_result", title=s["title"], url=s["url"]) for s in sources]
    return Mock(
        usage=Mock(input_tokens=input_tokens, output_tokens=output_tokens),
        content=[
            Mock(type="text", text=text),
            Mock(type="web_search_tool_result", content=search_items),
        ],
    )


def test_raises_without_an_api_key():
    with pytest.raises(ClaudeApiError):
        ClaudeApiClient("", "fake-model")


@pytest.mark.django_db
def test_generate_json_returns_validated_data():
    mock_client = Mock()
    mock_client.messages.create.return_value = _text_response('{"a": 1}')
    client = _make_client(mock_client)

    data = client.generate_json("prompt", purpose="trade_decision", validate=lambda d: d.get("a") == 1)
    assert data == {"a": 1}
    log = AiCallLog.objects.get(purpose="trade_decision", success=True)
    assert log.provider == "claude_api"
    assert log.tokens_input == 10
    assert log.tokens_output == 5
    assert log.cost_usd > 0


@pytest.mark.django_db
def test_generate_json_retries_once_then_gives_up():
    mock_client = Mock()
    mock_client.messages.create.return_value = _text_response("not json")
    client = _make_client(mock_client)

    data = client.generate_json("prompt", purpose="trade_decision", validate=lambda d: True)
    assert data is None
    assert mock_client.messages.create.call_count == 2


@pytest.mark.django_db
def test_generate_json_returns_none_when_validation_fails():
    mock_client = Mock()
    mock_client.messages.create.return_value = _text_response('{"a": 1}')
    client = _make_client(mock_client)

    data = client.generate_json("prompt", purpose="trade_decision", validate=lambda d: False)
    assert data is None


@pytest.mark.django_db
def test_generate_json_strips_markdown_fences():
    mock_client = Mock()
    mock_client.messages.create.return_value = _text_response('```json\n{"a": 1}\n```')
    client = _make_client(mock_client)

    data = client.generate_json("prompt", purpose="trade_decision", validate=lambda d: d.get("a") == 1)
    assert data == {"a": 1}


@pytest.mark.django_db
def test_call_failure_logs_and_raises():
    mock_client = Mock()
    mock_client.messages.create.side_effect = RuntimeError("boom")
    client = _make_client(mock_client)

    with pytest.raises(ClaudeApiError):
        client._call("prompt", purpose="trade_decision")
    log = AiCallLog.objects.get(purpose="trade_decision", success=False)
    assert log.provider == "claude_api"
    assert "boom" in log.error


@pytest.mark.django_db
def test_rate_limit_is_enforced():
    mock_client = Mock()
    mock_client.messages.create.return_value = _text_response('{"a": 1}')
    client = _make_client(mock_client, rate_limit_per_minute=1)

    client.generate_json("prompt", purpose="trade_decision", validate=lambda d: True)
    data = client.generate_json("prompt", purpose="trade_decision", validate=lambda d: True)
    assert data is None  # second call hits the per-minute cap and never reaches the API


@pytest.mark.django_db
def test_monthly_budget_is_enforced():
    mock_client = Mock()
    mock_client.messages.create.return_value = _text_response(
        '{"a": 1}', input_tokens=1_000_000, output_tokens=1_000_000,
    )
    client = _make_client(
        mock_client, rate_limit_per_minute=1000, monthly_budget_usd=1.0,
        input_price_per_mtok=3.0, output_price_per_mtok=15.0,
    )

    # First call costs $18 (way over the $1 budget), logged regardless of success.
    client.generate_json("prompt", purpose="trade_decision", validate=lambda d: True)
    data = client.generate_json("prompt", purpose="trade_decision", validate=lambda d: True)
    assert data is None
    with pytest.raises(MonthlyBudgetExceededError):
        client._check_budget()


@pytest.mark.django_db
def test_generate_json_with_search_returns_sources():
    mock_client = Mock()
    sources = [{"title": "Reuters", "url": "https://reuters.example/x"}]
    mock_client.messages.create.return_value = _search_response('{"a": 1}', sources)
    client = _make_client(mock_client)

    data = client.generate_json_with_search(
        "prompt", purpose="headline_web_search", validate=lambda d: d.get("a") == 1,
    )
    assert data["a"] == 1
    assert data["sources"] == sources


@pytest.mark.django_db
def test_generate_json_with_search_degrades_to_no_sources():
    mock_client = Mock()
    mock_client.messages.create.return_value = _text_response('{"a": 1}')
    client = _make_client(mock_client)

    data = client.generate_json_with_search(
        "prompt", purpose="headline_web_search", validate=lambda d: d.get("a") == 1,
    )
    assert data["a"] == 1
    assert data["sources"] == []


@pytest.mark.django_db
def test_get_configured_claude_api_client_returns_none_without_key():
    with patch("core.secrets_store.get_secret", return_value=""):
        assert get_configured_claude_api_client("fake-model") is None


@pytest.mark.django_db
def test_get_configured_claude_api_client_returns_client_with_key():
    with (
        patch("core.secrets_store.get_secret", return_value="a-real-key"),
        patch("ai.claude_api_client.Anthropic", return_value=Mock()),
    ):
        client = get_configured_claude_api_client("fake-model")
    assert isinstance(client, ClaudeApiClient)
    assert client.model == "fake-model"
