from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import NotificationEvent
from core.settings_store import set_setting
from execution.news_exit import check_news_exits, news_exit_savings_stats, simulate_without_news_exit
from journal.models import NewsExitEvent, Trade
from marketdata.models import CandleBar, SymbolSpec
from mt5.mock_client import MockMT5Client
from news.models import CalendarEvent, Headline, HeadlineSymbolEffect, NewsScoreSnapshot
from signals.models import Signal, SignalEvent, SignalTarget

pytestmark = pytest.mark.django_db


def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="x", server="demo")
    return client


def make_trade(client, *, direction="buy", open_price=2650.0, sl=2600.0, volume=0.1, symbol="XAUUSDm"):
    position = client.open_position(symbol, direction, volume, open_price, sl=sl, tp=2750.0)
    trade = Trade.objects.create(
        ticket=position.ticket, symbol=symbol, direction=direction, volume=volume,
        open_price=open_price, sl=sl, tp=2750.0, initial_sl_distance=abs(open_price - sl),
        opened_at=timezone.now(), is_demo=True,
    )
    return trade, position


def make_headline(*, impact=80.0, confidence=80.0, direction_xauusd="bearish", affects=True):
    headline = Headline.objects.create(
        headline="Fed signals aggressive rate hikes", url=f"http://example.com/{timezone.now().timestamp()}",
        content_hash=str(timezone.now().timestamp()), published_at=timezone.now(), analyzed=True,
        impact_score=impact, confidence_pct=confidence,
    )
    HeadlineSymbolEffect.objects.create(
        headline=headline, symbol="XAUUSD", affects=affects, direction=direction_xauusd,
    )
    return headline


def make_calendar_event(*, minutes_from_now=5, impact="high", currency="USD"):
    return CalendarEvent.objects.create(
        external_id=f"evt-{timezone.now().timestamp()}", event_time=timezone.now() + timedelta(minutes=minutes_from_now),
        currency=currency, title="US CPI", impact=impact,
    )


# --- no trigger / disabled --------------------------------------------------

def test_disabled_does_nothing():
    client = connected_client()
    trade, _position = make_trade(client)
    make_headline()
    set_setting("nx_enabled", False)

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is None


def test_no_trigger_no_action():
    client = connected_client()
    trade, _position = make_trade(client)

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is None
    assert NewsExitEvent.objects.count() == 0


# --- triggers (NX-01) --------------------------------------------------------

def test_scheduled_event_trigger_acts_when_in_profit():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2600.0)  # 1R = 50
    make_calendar_event(minutes_from_now=5)
    client._prices["XAUUSDm"] = 2680.0  # +0.6R, above nx_min_profit_r default 0.5

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is not None
    event = NewsExitEvent.objects.get(trade=trade)
    assert event.trigger_type == "scheduled"
    assert event.action == "partial_protect"
    assert NotificationEvent.objects.filter(kind="news_exit", symbol="XAUUSDm").exists()


def test_news_exit_notification_respects_its_toggle():
    set_setting("sig_alert_news_exit", False)
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2600.0)
    make_calendar_event(minutes_from_now=5)
    client._prices["XAUUSDm"] = 2680.0

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is not None  # the action itself still happens
    assert not NotificationEvent.objects.filter(kind="news_exit").exists()


def test_news_exit_action_mirrors_to_telegram_when_enabled():
    from unittest.mock import Mock, patch

    from core.secrets_store import set_secret

    set_secret("telegram_bot_token", "abc123")
    set_secret("telegram_chat_id", "999")
    set_setting("telegram_enabled", True)
    client = connected_client()
    make_trade(client, open_price=2650.0, sl=2600.0)
    make_calendar_event(minutes_from_now=5)
    client._prices["XAUUSDm"] = 2680.0

    with patch("core.telegram.requests.post") as mock_post:
        mock_response = Mock()
        mock_response.ok = True
        mock_post.return_value = mock_response
        check_news_exits(client)

    mock_post.assert_called_once()


def test_breaking_news_against_the_trade_triggers():
    client = connected_client()
    trade, _position = make_trade(client)  # buy -> bearish news is against it
    make_headline(direction_xauusd="bearish")
    client._prices["XAUUSDm"] = 2680.0

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is not None
    assert NewsExitEvent.objects.get(trade=trade).trigger_type == "breaking"


def test_breaking_news_supporting_the_trade_does_not_trigger():
    client = connected_client()
    trade, _position = make_trade(client)  # buy -> bullish news supports it
    make_headline(direction_xauusd="bullish")
    client._prices["XAUUSDm"] = 2680.0

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is None


def test_sentiment_flip_against_the_trade_triggers():
    client = connected_client()
    trade, _position = make_trade(client)  # buy -> a falling score is against it
    now = timezone.now()
    NewsScoreSnapshot.objects.create(symbol="XAUUSD", score=30.0)
    NewsScoreSnapshot.objects.filter(symbol="XAUUSD").update(computed_at=now - timedelta(minutes=20))
    NewsScoreSnapshot.objects.create(symbol="XAUUSD", score=-20.0)  # moved 50 points against a buy
    client._prices["XAUUSDm"] = 2680.0

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is not None
    assert NewsExitEvent.objects.get(trade=trade).trigger_type == "sentiment"


# --- profit gate (NX-03) -----------------------------------------------------

def test_not_in_profit_only_alerts_once_and_does_not_act():
    client = connected_client()
    trade, _position = make_trade(client)  # price starts at open, no profit
    make_headline()

    check_news_exits(client)
    check_news_exits(client)  # a second tick shouldn't alert again

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is None
    assert trade.news_exit_alert_sent is True
    assert NotificationEvent.objects.filter(kind="news_exit_alert").count() == 1


def test_becomes_profitable_later_still_acts():
    client = connected_client()
    trade, _position = make_trade(client)
    make_headline()
    check_news_exits(client)  # not profitable yet -> alert only
    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is None

    client._prices["XAUUSDm"] = 2680.0  # now comfortably in profit
    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is not None


# --- NX-05: no double action -------------------------------------------------

def test_already_triggered_trade_is_never_reconsidered():
    client = connected_client()
    _trade, _position = make_trade(client)
    make_headline()
    client._prices["XAUUSDm"] = 2680.0
    check_news_exits(client)
    first_count = NewsExitEvent.objects.count()

    make_headline(direction_xauusd="bearish")  # a second, independent trigger
    check_news_exits(client)

    assert NewsExitEvent.objects.count() == first_count


# --- actions (NX-02) ----------------------------------------------------------

def test_close_all_action_closes_the_whole_position():
    client = connected_client()
    trade, _position = make_trade(client)
    make_headline()
    client._prices["XAUUSDm"] = 2680.0
    set_setting("nx_action", "close_all")

    check_news_exits(client)

    assert client.positions_get() == []
    assert NewsExitEvent.objects.get(trade=trade).action == "close_all"


def test_tighten_action_locks_in_half_the_profit_without_closing():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2600.0)
    make_headline()
    client._prices["XAUUSDm"] = 2680.0  # +30 open profit
    set_setting("nx_action", "tighten")

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.sl == pytest.approx(2650.0 + 15.0, abs=0.5)  # half of the +30 move, locked in
    assert len(client.positions_get()) == 1
    assert client.positions_get()[0].volume == pytest.approx(0.1)  # nothing closed


def test_alert_only_action_never_auto_acts():
    client = connected_client()
    trade, _position = make_trade(client)
    make_headline()
    client._prices["XAUUSDm"] = 2680.0
    set_setting("nx_action", "alert_only")

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is not None  # the alert itself is the one-time action
    assert len(client.positions_get()) == 1
    assert client.positions_get()[0].volume == pytest.approx(0.1)
    assert NewsExitEvent.objects.get(trade=trade).action == "alert_only"


def test_sl_never_moves_backward_even_on_partial_protect():
    client = connected_client()
    _trade, position = make_trade(client, open_price=2650.0, sl=2649.9)  # already very close
    client.order_modify(position.ticket, sl=2649.9)
    make_headline()
    client._prices["XAUUSDm"] = 2680.0

    check_news_exits(client)

    remaining = client.positions_get()[0]
    assert remaining.sl >= 2649.9


# --- signal sync --------------------------------------------------------------

def test_partial_protect_on_a_signal_linked_trade_marks_target1_reached_and_syncs_current_sl():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2600.0, volume=0.05)
    sig = Signal.objects.create(
        symbol="XAUUSDm", direction="buy", entry_price=2650.0, sl_price=2600.0,
        risk_status="GREEN", risk_reason="", status="entry_triggered", suggested_volume=0.05,
        expires_at=timezone.now() + timedelta(minutes=60), mode="signals_only", trade=trade,
        entry_triggered_at=timezone.now(), current_sl=2600.0,
    )
    SignalTarget.objects.create(signal=sig, target_index=1, price=2700.0, close_pct=50.0, lot=0.02)
    SignalTarget.objects.create(signal=sig, target_index=2, price=2750.0, close_pct=50.0, lot=0.03)
    make_headline()
    client._prices["XAUUSDm"] = 2680.0

    check_news_exits(client)

    sig.refresh_from_db()
    trade.refresh_from_db()
    t1 = sig.targets.get(target_index=1)
    assert t1.reached
    assert sig.current_sl == trade.sl
    assert SignalEvent.objects.filter(signal=sig, event_type="news_exit").exists()


def test_close_all_on_a_signal_linked_trade_resolves_the_signal():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2600.0, volume=0.05)
    sig = Signal.objects.create(
        symbol="XAUUSDm", direction="buy", entry_price=2650.0, sl_price=2600.0,
        risk_status="GREEN", risk_reason="", status="entry_triggered", suggested_volume=0.05,
        expires_at=timezone.now() + timedelta(minutes=60), mode="signals_only", trade=trade,
        entry_triggered_at=timezone.now(), current_sl=2600.0,
    )
    SignalTarget.objects.create(signal=sig, target_index=1, price=2700.0, close_pct=100.0, lot=0.05)
    make_headline()
    client._prices["XAUUSDm"] = 2680.0
    set_setting("nx_action", "close_all")

    check_news_exits(client)

    sig.refresh_from_db()
    assert sig.status == "cancelled"
    assert sig.resolved_at is not None
    assert sig.result_r is not None


# --- STRAT-JPY-01: intervention-risk spike feeds the same news-exit logic ---

def seed_jpy_intervention_candles():
    """An H1 uptrend for USD/JPY, then a sharp M15 drop against it inside
    the current 2-hour pause window — the BoJ-style intervention signal.
    """
    h1_bars = []
    price = 148.0
    for i in range(250):
        h1_bars.append(CandleBar(
            symbol="USDJPYm", timeframe="H1", time=i * 3600,
            open=price, high=price + 0.05, low=price - 0.05, close=price, volume=10,
        ))
        price += 0.01
    CandleBar.objects.bulk_create(h1_bars)

    base_time = 250 * 3600
    m15_bars = [
        CandleBar(
            symbol="USDJPYm", timeframe="M15", time=base_time + i * 900,
            open=150.0, high=150.1, low=149.9, close=150.0, volume=5,
        )
        for i in range(7)
    ]
    m15_bars.append(CandleBar(
        symbol="USDJPYm", timeframe="M15", time=base_time + 7 * 900,
        open=150.0, high=150.1, low=140.0, close=140.0, volume=5,  # sharp drop against the uptrend
    ))
    CandleBar.objects.bulk_create(m15_bars)


def test_jpy_intervention_spike_triggers_news_exit_on_an_open_usdjpy_trade():
    client = connected_client()
    trade, _position = make_trade(client, symbol="USDJPYm", open_price=150.000, sl=149.000, volume=0.1)
    seed_jpy_intervention_candles()
    client._prices["USDJPYm"] = 150.600  # enough profit to clear nx_min_profit_r

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is not None
    assert NewsExitEvent.objects.get(trade=trade).trigger_type == "intervention"


def test_no_intervention_spike_does_not_trigger_on_an_open_usdjpy_trade():
    client = connected_client()
    trade, _position = make_trade(client, symbol="USDJPYm", open_price=150.000, sl=149.000, volume=0.1)
    client._prices["USDJPYm"] = 150.500

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is None


def test_jpy_intervention_does_not_affect_other_symbols():
    client = connected_client()
    trade, _position = make_trade(client)  # XAUUSDm
    seed_jpy_intervention_candles()
    client._prices["XAUUSDm"] = 2650.0  # flat — no other trigger either

    check_news_exits(client)

    trade.refresh_from_db()
    assert trade.news_exit_triggered_at is None


# --- NX-07: proof simulation --------------------------------------------------

def test_simulate_without_news_exit_returns_none_with_no_cached_candles():
    client = connected_client()
    trade, _position = make_trade(client)
    event = NewsExitEvent.objects.create(
        trade=trade, trigger_type="breaking", detail="x", action="partial_protect",
        price=2680.0, original_sl=2600.0, original_tp=2750.0,
    )
    assert simulate_without_news_exit(event) is None


def test_simulate_without_news_exit_finds_the_original_tp_hit():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2600.0, volume=0.1)
    SymbolSpec.objects.create(
        symbol="XAUUSDm", point=0.01, contract_size=100.0, tick_value=1.0, trade_stops_level=50,
        volume_min=0.01, volume_max=50.0, volume_step=0.01,
    )
    event = NewsExitEvent.objects.create(
        trade=trade, trigger_type="breaking", detail="x", action="partial_protect",
        price=2680.0, original_sl=2600.0, original_tp=2700.0,
    )
    base_time = int(event.created_at.timestamp()) + 1
    CandleBar.objects.create(
        symbol="XAUUSDm", timeframe="M15", time=base_time, open=2680.0, high=2705.0, low=2675.0, close=2702.0, volume=10,
    )

    pnl = simulate_without_news_exit(event)

    assert pnl == pytest.approx((2700.0 - 2650.0) * 0.1 * 100.0)


def test_news_exit_savings_stats_aggregates_actual_minus_simulated():
    client = connected_client()
    trade, _position = make_trade(client, open_price=2650.0, sl=2600.0, volume=0.1)
    trade.pnl = 20.0  # what actually happened (e.g. closed early for a smaller gain)
    trade.save(update_fields=["pnl"])
    SymbolSpec.objects.create(
        symbol="XAUUSDm", point=0.01, contract_size=100.0, tick_value=1.0, trade_stops_level=50,
        volume_min=0.01, volume_max=50.0, volume_step=0.01,
    )
    event = NewsExitEvent.objects.create(
        trade=trade, trigger_type="breaking", detail="x", action="partial_protect",
        price=2670.0, original_sl=2600.0, original_tp=2700.0,
    )
    base_time = int(event.created_at.timestamp()) + 1
    CandleBar.objects.create(
        symbol="XAUUSDm", timeframe="M15", time=base_time, open=2670.0, high=2705.0, low=2665.0, close=2702.0, volume=10,
    )  # original TP would have hit too -> simulated pnl = (2700-2650)*0.1*100 = 500

    stats = news_exit_savings_stats()

    assert stats["count"] == 1
    assert stats["total_saved_usd"] == pytest.approx(20.0 - 500.0)
