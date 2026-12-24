import pytest

from core.models import Setting
from core.secrets_store import get_secret, set_secret


@pytest.mark.django_db
def test_default_secret_is_empty_string():
    assert get_secret("news_finnhub_api_key") == ""


@pytest.mark.django_db
def test_set_then_get_round_trips():
    set_secret("news_finnhub_api_key", "sk-test-123")
    assert get_secret("news_finnhub_api_key") == "sk-test-123"


@pytest.mark.django_db
def test_stored_value_is_not_plaintext():
    set_secret("ai_gemini_api_key", "super-secret-key")
    row = Setting.objects.filter(key="ai_gemini_api_key").first()
    assert "super-secret-key" not in row.value


@pytest.mark.django_db
def test_clearing_a_secret_with_empty_string():
    set_secret("news_finnhub_api_key", "sk-test-123")
    set_secret("news_finnhub_api_key", "")
    assert get_secret("news_finnhub_api_key") == ""
