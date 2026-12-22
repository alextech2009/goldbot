import pytest

from backtest.jobs import process_pending_backtests
from backtest.models import BacktestRun
from marketdata.models import SymbolSpec
from mt5.mock_client import MockMT5Client


@pytest.fixture
def connected_client():
    client = MockMT5Client()
    client.connect(login=1, password="hunter2", server="Mock")
    return client


def _seed_spec(symbol="XAUUSDm"):
    SymbolSpec.objects.update_or_create(
        symbol=symbol, defaults={
            "point": 0.01, "contract_size": 100.0, "tick_value": 1.0, "trade_stops_level": 50,
            "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
        },
    )


@pytest.mark.django_db
def test_no_pending_run_does_nothing(connected_client):
    assert process_pending_backtests(connected_client) is False


@pytest.mark.django_db
def test_missing_symbol_spec_marks_the_run_failed(connected_client):
    run = BacktestRun.objects.create(symbol="XAUUSDm", months=1)
    processed = process_pending_backtests(connected_client)
    assert processed is True
    run.refresh_from_db()
    assert run.status == "failed"
    assert "symbol spec" in run.error


@pytest.mark.django_db
def test_a_valid_run_completes_and_stores_results(connected_client):
    _seed_spec()
    run = BacktestRun.objects.create(symbol="XAUUSDm", months=1)
    processed = process_pending_backtests(connected_client)
    assert processed is True
    run.refresh_from_db()
    assert run.status == "done"
    assert run.started_at is not None
    assert run.completed_at is not None
    assert "overall" in run.results
    assert "in_sample" in run.results
    assert "out_of_sample" in run.results
    assert run.results["starting_balance"] == 1000.0


@pytest.mark.django_db
def test_only_the_oldest_pending_run_is_processed(connected_client):
    _seed_spec()
    first = BacktestRun.objects.create(symbol="XAUUSDm", months=1)
    second = BacktestRun.objects.create(symbol="XAUUSDm", months=1)
    process_pending_backtests(connected_client)
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.status == "done"
    assert second.status == "pending"
