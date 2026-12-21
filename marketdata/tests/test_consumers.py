import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser

from marketdata.consumers import MarketConsumer


async def _connect_and_disconnect(user):
    communicator = WebsocketCommunicator(MarketConsumer.as_asgi(), "/ws/market/")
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
