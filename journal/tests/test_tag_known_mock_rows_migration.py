"""Exercises journal/migrations/0007_tag_known_mock_rows.py's own data
step directly against the real app registry, same convention as
signals/tests/test_existing_install_migration.py — the models it touches
(journal.Trade, journal.DailyStats) haven't changed shape since.
"""

import importlib

import pytest
from django.apps import apps
from django.utils import timezone

from journal.models import DailyStats, Trade

_migration = importlib.import_module("journal.migrations.0007_tag_known_mock_rows")
tag_known_mock_rows = _migration.tag_known_mock_rows

pytestmark = pytest.mark.django_db


def test_tags_a_trade_with_a_synthetic_ticket_and_no_source_yet():
    trade = Trade.objects.create(
        ticket=100005, symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.08,
        opened_at=timezone.now(), source="",
    )
    tag_known_mock_rows(apps, None)
    trade.refresh_from_db()
    assert trade.source == "mock"


def test_never_tags_a_trade_with_a_real_looking_ticket():
    trade = Trade.objects.create(
        ticket=887234551, symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.08,
        opened_at=timezone.now(), source="",
    )
    tag_known_mock_rows(apps, None)
    trade.refresh_from_db()
    assert trade.source == ""


def test_never_overwrites_a_trade_that_already_has_a_source():
    trade = Trade.objects.create(
        ticket=100005, symbol="EURUSDm", direction="buy", volume=0.1, open_price=1.08,
        opened_at=timezone.now(), source="manual_override",
    )
    tag_known_mock_rows(apps, None)
    trade.refresh_from_db()
    assert trade.source == "manual_override"


def test_tags_daily_stats_with_the_mock_balance_signature():
    stats = DailyStats.objects.create(date="2026-12-22", starting_balance=33.0, source="")
    tag_known_mock_rows(apps, None)
    stats.refresh_from_db()
    assert stats.source == "mock"


def test_never_tags_daily_stats_with_a_different_balance():
    stats = DailyStats.objects.create(date="2026-12-31", starting_balance=100.0, source="")
    tag_known_mock_rows(apps, None)
    stats.refresh_from_db()
    assert stats.source == ""
