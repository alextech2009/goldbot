from unittest.mock import Mock, patch

import pytest

from ai.gemini_client import (
    AiClientError,
    GeminiClient,
    _strip_code_fences,
)
from ai.models import AiCallLog


def _make_client(mock_genai_client, **kwargs):
    with patch("ai.gemini_client.genai.Client", return_value=mock_genai_client):
        return GeminiClient("fake-key", "fake-model", **kwargs)


def test_raises_without_an_api_key():
    with pytest.raises(AiClientError):
        GeminiClient("", "fake-model")


def test_strip_code_fences_removes_markdown_json_fence():
    assert _strip_code_fences('```json\n{"a": 1}\n```') == '{"a": 1}'


def test_strip_code_fences_leaves_plain_json_alone():
    assert _strip_code_fences('{"a": 1}') == '{"a": 1}'


@pytest.mark.django_db
def test_generate_json_returns_validated_data():
    mock_genai_client = Mock()
    mock_genai_client.models.generate_content.return_value = Mock(text='{"a": 1}', usage_metadata=None)
    client = _make_client(mock_genai_client)

    data = client.generate_json("prompt", purpose="trade_plan", validate=lambda d: d.get("a") == 1)
    assert data == {"a": 1}
    assert AiCallLog.objects.filter(purpose="trade_plan", success=True).count() == 1


@pytest.mark.django_db
def test_generate_json_retries_once_then_gives_up():
    mock_genai_client = Mock()
    mock_genai_client.models.generate_content.return_value = Mock(text="not json", usage_metadata=None)
    client = _make_client(mock_genai_client)

    data = client.generate_json("prompt", purpose="trade_plan", validate=lambda d: True)
    assert data is None
    assert mock_genai_client.models.generate_content.call_count == 2


@pytest.mark.django_db
def test_generate_json_returns_none_when_validation_fails():
    mock_genai_client = Mock()
    mock_genai_client.models.generate_content.return_value = Mock(text='{"a": 1}', usage_metadata=None)
    client = _make_client(mock_genai_client)

    data = client.generate_json("prompt", purpose="trade_plan", validate=lambda d: False)
    assert data is None


@pytest.mark.django_db
def test_generate_json_strips_markdown_fences():
    mock_genai_client = Mock()
    mock_genai_client.models.generate_content.return_value = Mock(text='```json\n{"a": 1}\n```', usage_metadata=None)
    client = _make_client(mock_genai_client)

    data = client.generate_json("prompt", purpose="trade_plan", validate=lambda d: d.get("a") == 1)
    assert data == {"a": 1}


@pytest.mark.django_db
def test_call_failure_logs_and_raises():
    mock_genai_client = Mock()
    mock_genai_client.models.generate_content.side_effect = RuntimeError("boom")
    client = _make_client(mock_genai_client)

    with pytest.raises(AiClientError):
        client._call("prompt", purpose="trade_plan", json_mode=True)
    assert AiCallLog.objects.filter(purpose="trade_plan", success=False).count() == 1


@pytest.mark.django_db
def test_rate_limit_is_enforced():
    mock_genai_client = Mock()
    mock_genai_client.models.generate_content.return_value = Mock(text='{"a": 1}', usage_metadata=None)
    client = _make_client(mock_genai_client, rate_limit_per_minute=1)

    client.generate_json("prompt", purpose="trade_plan", validate=lambda d: True)
    data = client.generate_json("prompt", purpose="trade_plan", validate=lambda d: True)
    assert data is None  # second call hits the per-minute cap and never reaches the API


@pytest.mark.django_db
def test_daily_cap_is_enforced():
    mock_genai_client = Mock()
    mock_genai_client.models.generate_content.return_value = Mock(text='{"a": 1}', usage_metadata=None)
    client = _make_client(mock_genai_client, rate_limit_per_minute=1000, daily_call_cap=1)

    client.generate_json("prompt", purpose="trade_plan", validate=lambda d: True)
    data = client.generate_json("prompt", purpose="trade_plan", validate=lambda d: True)
    assert data is None
