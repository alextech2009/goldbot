import pytest

from core.settings_store import get_setting
from execution.recovery import recover_open_positions
from journal.models import Trade
from mt5.mock_client import MockMT5Client

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


def test_recovers_an_untracked_position_with_our_magic_number():
    client = connected_client()
    magic = get_setting("exec_magic_number")
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, sl=2640.0, tp=2670.0, magic=magic)

    recovered = recover_open_positions(client)

    assert recovered == 1
    trade = Trade.objects.get()
    assert trade.symbol == "XAUUSDm"
    assert trade.sl == 2640.0
    assert trade.initial_sl_distance == pytest.approx(10.0)


def test_ignores_positions_with_a_different_magic_number():
    client = connected_client()
    client.open_position("XAUUSDm", "buy", 0.1, 2650.0, sl=2640.0, magic=999999)
    recovered = recover_open_positions(client)
    assert recovered == 0
    assert Trade.objects.count() == 0


def test_skips_positions_already_tracked():
    client = connected_client()
    magic = get_setting("exec_magic_number")
    position = client.open_position("XAUUSDm", "buy", 0.1, 2650.0, sl=2640.0, magic=magic)
    Trade.objects.create(
        ticket=position.ticket, symbol="XAUUSDm", direction="buy", volume=0.1,
        open_price=2650.0, sl=2640.0, initial_sl_distance=10.0, opened_at="2026-01-01T00:00:00Z", is_demo=True,
    )
    recovered = recover_open_positions(client)
    assert recovered == 0
    assert Trade.objects.count() == 1
