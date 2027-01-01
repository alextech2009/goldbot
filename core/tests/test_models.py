import pytest
from django.utils import timezone

from core.models import BotHeartbeat

pytestmark = pytest.mark.django_db


def test_beat_records_the_server_time_when_given():
    now = timezone.now()
    heartbeat = BotHeartbeat.beat(mt5_connected=True, server_time=now)
    assert heartbeat.last_server_time == now


def test_beat_without_a_server_time_preserves_the_last_known_one():
    now = timezone.now()
    BotHeartbeat.beat(mt5_connected=True, server_time=now)

    heartbeat = BotHeartbeat.beat(mt5_connected=True)  # e.g. a loop iteration with no fresh tick

    assert heartbeat.last_server_time == now
