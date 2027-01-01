import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone

from news.consumers import NewsConsumer, build_news_snapshot
from news.models import Headline, NewsScoreSnapshot
from news.symbols import CANONICAL_SYMBOLS


async def _connect_and_disconnect(user):
    communicator = WebsocketCommunicator(NewsConsumer.as_asgi(), "/ws/news/")
    communicator.scope["user"] = user
    connected, _ = await communicator.connect()
    await communicator.disconnect()
    return connected


@pytest.mark.django_db
def test_anonymous_connection_is_rejected():
    connected = async_to_sync(_connect_and_disconnect)(AnonymousUser())
    assert connected is False


@pytest.mark.django_db
def test_authenticated_connection_is_accepted():
    user = get_user_model().objects.create_user(username="trader", password="correct-horse-battery")
    connected = async_to_sync(_connect_and_disconnect)(user)
    assert connected is True


@pytest.mark.django_db
def test_build_news_snapshot_includes_only_analyzed_headlines():
    Headline.objects.create(
        source="Reuters", headline="Analyzed one", url="https://a", content_hash="a",
        published_at=timezone.now(), analyzed=True, impact_score=80.0, confidence_pct=70.0,
    )
    Headline.objects.create(
        source="Reuters", headline="Not analyzed", url="https://b", content_hash="b",
        published_at=timezone.now(), analyzed=False,
    )
    snapshot = build_news_snapshot()
    headlines = [h["headline"] for h in snapshot["headlines"]]
    assert "Analyzed one" in headlines
    assert "Not analyzed" not in headlines


@pytest.mark.django_db
def test_build_news_snapshot_includes_score_history_per_symbol():
    NewsScoreSnapshot.objects.create(symbol="XAUUSD", score=42.0)
    snapshot = build_news_snapshot()
    assert snapshot["scores"]["XAUUSD"]["current"] == 42.0
    assert snapshot["scores"]["EURUSD"]["current"] == 0.0


@pytest.mark.django_db
def test_build_news_snapshot_with_no_data_is_still_well_formed():
    snapshot = build_news_snapshot()
    assert snapshot["headlines"] == []
    assert set(snapshot["scores"].keys()) == set(CANONICAL_SYMBOLS)
