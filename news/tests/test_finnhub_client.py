from unittest.mock import Mock, patch

import pytest
import requests

from news.finnhub_client import NewsFetchError, fetch_crypto_news, fetch_general_news

SAMPLE_ITEM = {
    "category": "general",
    "datetime": 1700000000,
    "headline": "Fed signals rate path uncertainty",
    "id": 12345,
    "image": "https://example.com/image.png",
    "related": "",
    "source": "Reuters",
    "summary": "The Federal Reserve ...",
    "url": "https://example.com/story",
}


def test_raises_without_an_api_key():
    with pytest.raises(NewsFetchError):
        fetch_general_news("")


@patch("news.finnhub_client.requests.get")
def test_returns_parsed_items_on_success(mock_get):
    mock_get.return_value = Mock(status_code=200, json=lambda: [SAMPLE_ITEM])
    items = fetch_general_news("fake-key")
    assert items == [SAMPLE_ITEM]
    mock_get.assert_called_once()
    assert mock_get.call_args.kwargs["params"]["token"] == "fake-key"


@patch("news.finnhub_client.requests.get")
def test_raises_on_non_200(mock_get):
    mock_get.return_value = Mock(status_code=403, text="forbidden")
    with pytest.raises(NewsFetchError):
        fetch_general_news("fake-key")


@patch("news.finnhub_client.requests.get")
def test_raises_on_network_error(mock_get):
    mock_get.side_effect = requests.ConnectionError("no route")
    with pytest.raises(NewsFetchError):
        fetch_general_news("fake-key")


@patch("news.finnhub_client.requests.get")
def test_raises_on_invalid_json(mock_get):
    def _raise():
        raise ValueError("bad json")

    mock_get.return_value = Mock(status_code=200, json=_raise)
    with pytest.raises(NewsFetchError):
        fetch_general_news("fake-key")


@patch("news.finnhub_client.requests.get")
def test_raises_on_unexpected_shape(mock_get):
    mock_get.return_value = Mock(status_code=200, json=lambda: {"not": "a list"})
    with pytest.raises(NewsFetchError):
        fetch_general_news("fake-key")


def test_fetch_general_news_requests_the_general_category():
    with patch("news.finnhub_client.requests.get") as mock_get:
        mock_get.return_value = Mock(status_code=200, json=list)
        fetch_general_news("fake-key")
        assert mock_get.call_args.kwargs["params"]["category"] == "general"


def test_fetch_crypto_news_requests_the_crypto_category():
    with patch("news.finnhub_client.requests.get") as mock_get:
        mock_get.return_value = Mock(status_code=200, json=lambda: [SAMPLE_ITEM])
        items = fetch_crypto_news("fake-key")
        assert items == [SAMPLE_ITEM]
        assert mock_get.call_args.kwargs["params"]["category"] == "crypto"


def test_fetch_crypto_news_raises_without_an_api_key():
    with pytest.raises(NewsFetchError):
        fetch_crypto_news("")
